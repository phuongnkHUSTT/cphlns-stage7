#!/usr/bin/env python3
"""A6 nghiệm thu: bộ kiểm tra phải chấp nhận lời giải đúng và bắt được từng loại lỗi được cố ý đưa vào.

Dùng:  python3 test_checker.py <instance.json> <solution.json>
(solution.json là lời giải hợp lệ do `vrp --run ... out=` xuất ra cho instance đó.)
"""
import copy
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import check_solution as cs  # noqa: E402


def run(inst_obj, sol_obj, expect_policy=None):
    with tempfile.TemporaryDirectory() as d:
        ip, sp = os.path.join(d, "i.json"), os.path.join(d, "s.json")
        json.dump(inst_obj, open(ip, "w"))
        json.dump(sol_obj, open(sp, "w"))
        try:
            rep, _ = cs.check(ip, sp, legacy_h=LEGACY_H, expect_policy=expect_policy)
        except (ValueError, KeyError, TypeError, IndexError) as ex:
            return {f"read:{type(ex).__name__}"}
        return {e["constraint"] for e in rep.errors}


LEGACY_H = 40


def split_lane(lanes):
    """Một làn xe tải có chuyến bị tách (mảnh không về kho theo sau là phần dư); trả (làn, chỉ số mảnh dư)."""
    for lane in lanes:
        if lane["mode"] != "truck":
            continue
        for j in range(1, len(lane["trips"])):
            if not lane["trips"][j - 1]["returns_to_depot"] and lane["trips"][j]["start_node"] != 0 and lane["trips"][j]["stops"]:
                return lane, j
    return None, None


def both(sol, fn):
    """Áp cùng một thay đổi cho kế hoạch lần họp cuối và lời giải cuối (để hai bản vẫn trùng nhau)."""
    fn(sol["final"]["lanes"])
    fn(sol["plans"][-1]["lanes"])


def first_trip(lanes, mode=None, min_stops=1):
    for lane in lanes:
        if mode and lane["mode"] != mode:
            continue
        for t in lane["trips"]:
            if t["start_node"] == 0 and t["returns_to_depot"] and len(t["stops"]) >= min_stops:
                return lane, t
    return None, None


def main(ipath, spath, legacy_h=40):
    global LEGACY_H
    LEGACY_H = legacy_h
    inst = json.load(open(ipath))
    sol = json.load(open(spath))
    generator = "fleets" in inst
    results = []

    def case(name, expect, i_obj, s_obj):
        got = run(i_obj, s_obj)
        ok = expect in got if expect else not got
        results.append((name, expect or "không lỗi", sorted(got), ok))

    case("lời giải gốc", None, inst, sol)

    # 1. Quá tải: giảm sức chứa xe tải xuống dưới tải lớn nhất của một chuyến.
    i2 = copy.deepcopy(inst)
    if generator:
        i2["fleets"]["truck"]["capacity_kg"] = 1e-3
    else:
        i2["truck_cap"] = 1e-3
    case("quá tải", "capacity", i2, sol)

    # 2. Cửa sổ thời gian: đóng cửa sổ của một đơn được phục vụ trước giờ phục vụ thực.
    lane, t = first_trip(sol["final"]["lanes"])
    req, start = t["stops"][0], t["service_starts"][0]
    i3 = copy.deepcopy(inst)
    if generator:
        i3["requests"][req]["latest_s"] = start - 1.0
        i3["requests"][req]["earliest_s"] = min(i3["requests"][req]["earliest_s"], start - 1.0)
    else:
        i3["requests"][req][6] = start - 1.0
        i3["requests"][req][5] = min(i3["requests"][req][5], start - 1.0)
    case("quá hạn l_i", "time_window", i3, sol)

    # 3. Thiếu cam kết: xoá một đơn đã nhận khỏi lời giải cuối.
    s4 = copy.deepcopy(sol)
    _, t4 = first_trip(s4["final"]["lanes"], min_stops=2)
    t4["stops"].pop()
    t4["service_starts"].pop()
    t4["arrivals"].pop()
    case("thiếu cam kết", "commitment", inst, s4)

    # 4. Trùng đơn: chép một đơn sang thêm một chuyến nữa.
    s5 = copy.deepcopy(sol)
    _, t5 = first_trip(s5["final"]["lanes"], min_stops=1)
    t5["stops"].append(t5["stops"][0])
    t5["service_starts"].append(t5["service_starts"][-1] + 1e6)
    t5["arrivals"].append(t5["service_starts"][-1])
    case("trùng đơn", "duplicate", inst, s5)

    # 5. Sai doanh thu: solver báo lợi nhuận cao hơn thực tế.
    s6 = copy.deepcopy(sol)
    s6["summary"]["value"] += 100.0
    s6["summary"]["profit"] += 100.0
    case("sai doanh thu", "objective", inst, s6)

    # 6. Phục vụ đơn bị từ chối.
    rej = next((i for e in sol["epochs"] for i in e["rejected"]), None)
    if rej is not None:
        s7 = copy.deepcopy(sol)
        _, t7 = first_trip(s7["final"]["lanes"], min_stops=1)
        t7["stops"].append(rej)
        t7["service_starts"].append(1e9)
        t7["arrivals"].append(1e9)
        case("phục vụ đơn bị từ chối", "admission", inst, s7)

    # 7. L^W: siết hạn giữ hàng xuống 1 giây.
    i8 = copy.deepcopy(inst)
    if generator:
        i8["pickup_to_depot_limit_s"] = 1.0
    else:
        i8["max_wait"] = 1.0
    case("vượt L^W", "max_wait", i8, sol)

    # 8. Endurance drone: siết L^D xuống 1 giây (chỉ khi có chuyến drone).
    if first_trip(sol["final"]["lanes"], mode="drone")[1] is not None:
        i9 = copy.deepcopy(inst)
        if generator:
            i9["fleets"]["drone"]["endurance_s"] = 1.0
        else:
            i9["drone_lim"] = 1.0
        case("vượt endurance drone", "endurance", i9, sol)

    # 9. Sửa quá khứ: trong kế hoạch của một lần họp, đổi điểm dừng của một chuyến đã khởi hành trước lần họp kế tiếp.
    s10 = copy.deepcopy(sol)
    times = [e["t"] for e in s10["epochs"]]
    done = False
    for h in range(len(times) - 1):
        for lane in s10["plans"][h]["lanes"]:
            for t in lane["trips"]:
                if t["start_node"] == 0 and t["returns_to_depot"] and t["depart"] < times[h + 1] and len(t["stops"]) >= 1:
                    t["stops"][0] = (t["stops"][0] + 1) % len(inst["requests"])
                    done = True
                    break
            if done:
                break
        if done:
            break
    if done:
        case("sửa quá khứ", "past_modified", inst, s10)

    # 10. Quyết định sai lần họp: ghi một đơn được nhận muộn hơn một lần họp.
    s11 = copy.deepcopy(sol)
    for h in range(len(s11["epochs"]) - 1):
        if s11["epochs"][h]["accepted"]:
            i = s11["epochs"][h]["accepted"].pop()
            s11["epochs"][h + 1]["accepted"].append(i)
            break
    case("quyết định sai lần họp", "decision", inst, s11)

    # 11. Thời gian di chuyển: kéo giờ bắt đầu phục vụ điểm thứ hai về ngay sau điểm đầu (nhanh hơn tốc độ xe).
    s12 = copy.deepcopy(sol)
    _, t12 = first_trip(s12["final"]["lanes"], min_stops=2)
    if t12 is not None:
        t12["service_starts"][1] = t12["service_starts"][0]
        case("đi nhanh hơn tốc độ xe", "travel_time", inst, s12)

    # 12. Mô phỏng dừng trước T: bỏ 3 lần họp cuối (cùng quyết định và kế hoạch của chúng); lời giải cuối = kế hoạch còn lại cuối.
    s13 = copy.deepcopy(sol)
    s13["epochs"] = s13["epochs"][:-3]
    s13["plans"] = s13["plans"][:-3]
    s13["final"]["lanes"] = copy.deepcopy(s13["plans"][-1]["lanes"])
    case("dừng trước T", "decision_grid", inst, s13)
    late = [i for e in sol["epochs"][-3:] for i in e["accepted"] + e["rejected"]]
    if late:
        case("dừng trước T: đơn chưa được quyết định", "decision", inst, s13)

    # 13. Một xe tải vật lý khai báo thành hai làn cùng chỉ số (hai chuyến chạy song song), lưới quyết định vẫn đúng.
    def dup_lane(lanes):
        for lane in lanes:
            if lane["mode"] == "truck":
                phys = cs.physical_trips(lane)
                if len(phys) >= 2:
                    n_first = len(phys[0]["_pieces"])
                    moved = lane["trips"][n_first:]
                    lane["trips"] = lane["trips"][:n_first]
                    lanes.append({"mode": "truck", "index": lane["index"], "trips": moved})
                    return
        # không xe tải nào có hai chuyến: khai báo lại nguyên một làn xe tải với cùng chỉ số
        truck = next(lane for lane in lanes if lane["mode"] == "truck")
        lanes.append(copy.deepcopy(truck))
    s14 = copy.deepcopy(sol)
    both(s14, dup_lane)
    case("một xe khai báo hai lần", "fleet", inst, s14)

    # 14. Chỉ số xe ngoài đội.
    s15 = copy.deepcopy(sol)
    both(s15, lambda lanes: lanes[0].__setitem__("index", 99))
    case("chỉ số xe không hợp lệ", "fleet", inst, s15)

    # 15. Giờ đến sai: lùi giờ đến điểm thứ hai của một chuyến (giờ phục vụ giữ nguyên).
    def bad_arrival(lanes):
        _, t = first_trip(lanes, min_stops=2)
        t["arrivals"][1] -= 5.0
    s16 = copy.deepcopy(sol)
    both(s16, bad_arrival)
    case("giờ đến khác giờ rời + d/v", "travel_time", inst, s16)

    # 16. Phần dư của chuyến bị tách rời điểm tách trước khi phục vụ xong (dời cả giờ đến cho nhất quán).
    lane17, j17 = split_lane(sol["final"]["lanes"])
    if lane17 is not None:
        def early_split(lanes):
            ln, j = split_lane(lanes)
            piece = ln["trips"][j]
            piece["depart"] -= 50.0
            piece["arrivals"] = [a - 50.0 for a in piece["arrivals"]]
        s17 = copy.deepcopy(sol)
        both(s17, early_split)
        case("phần dư rời điểm tách quá sớm", "split_departure", inst, s17)

    # 17. Giờ về kho của một chuyến đã chạy xong bị sửa ở lời giải cuối và kế hoạch cuối.
    def late_return(lanes):
        _, t = first_trip(lanes, min_stops=1)
        t["return"] += 10.0
    s18 = copy.deepcopy(sol)
    both(s18, late_return)
    case("sửa giờ về kho của chuyến đã khoá", "past_modified", inst, s18)

    # 18. Lời giải cuối khác kế hoạch của lần họp cuối.
    s19 = copy.deepcopy(sol)
    s19["final"]["lanes"][0]["trips"][0]["dist"] = -1.0 if s19["final"]["lanes"][0]["trips"] else None
    if s19["final"]["lanes"][0]["trips"]:
        case("lời giải cuối khác kế hoạch cuối", "continuity", inst, s19)

    # 19. Thiếu trường chi phí trong số đo solver báo.
    s20 = copy.deepcopy(sol)
    del s20["summary"]["cost"]
    case("thiếu trường cost", "objective", inst, s20)

    # 20. Ánh xạ ID gốc sai (đổi chỗ hai ID) và thiếu ánh xạ.
    if generator:
        s21 = copy.deepcopy(sol)
        s21["source_ids"][0], s21["source_ids"][1] = s21["source_ids"][1], s21["source_ids"][0]
        case("source_ids sai", "mapping", inst, s21)
        s22 = copy.deepcopy(sol)
        s22["source_ids"] = None
        case("thiếu source_ids", "mapping", inst, s22)

    # 21. Kế hoạch lần họp kế tiếp (không phải lời giải cuối) sửa phần đã khoá của lần họp trước.
    s23 = copy.deepcopy(sol)
    times = [e["t"] for e in s23["epochs"]]
    hit = False
    for h in range(len(times) - 2):
        nxt = s23["plans"][h + 1]["lanes"]
        for lane in nxt:
            if lane["mode"] != "truck":
                continue
            for t in lane["trips"]:
                if t["start_node"] == 0 and t["depart"] < times[h + 1] and len(t["stops"]) >= 1 and t["service_starts"][0] < times[h + 1]:
                    t["service_starts"][0] += 1.0
                    hit = True
                    break
            if hit:
                break
        if hit:
            break
    if hit:
        case("kế hoạch kế tiếp sửa phần đã khoá", "past_modified", inst, s23)

    # rc6: chính sách cam kết và bộ đếm tái phân công. Lời giải gốc chạy Fully-flexible; nếu có cam kết đổi xe giữa hai kế hoạch
    # công bố thì khai man chính sách Vehicle-fixed / Mode-fixed phải bị bắt; khai sai bộ đếm cũng phải bị bắt.
    s24 = copy.deepcopy(sol)
    s24["summary"]["policy"] = "vehicle_fixed"
    maps = [cs.vehicle_of(p["lanes"]) for p in sol["plans"]]
    moved = any(i in maps[h - 1] and maps[h - 1][i] != v for h in range(1, len(maps)) for i, v in maps[h].items())
    if moved:
        case("khai man Vehicle-fixed", "policy", inst, s24)
    mode_moved = any(i in maps[h - 1] and maps[h - 1][i][:5] != v[:5] for h in range(1, len(maps)) for i, v in maps[h].items())
    if mode_moved:
        s25 = copy.deepcopy(sol)
        s25["summary"]["policy"] = "mode_fixed"
        case("khai man Mode-fixed", "policy", inst, s25)
    if "plan_reassign_vehicle" in sol["summary"]:
        s26 = copy.deepcopy(sol)
        s26["summary"]["plan_reassign_vehicle"] += 1
        case("sai bộ đếm tái phân công", "policy_counter", inst, s26)

    # rc7: chính sách kỳ vọng từ kịch bản và trường bắt buộc của định dạng 2.
    if sol.get("format") == "cphlns-solution-2":
        got = run(inst, sol, expect_policy="vehicle_fixed")
        if moved:
            results.append(("kịch bản đòi Vehicle-fixed", "policy_expected", sorted(got), "policy_expected" in got and "policy" in got))
        s27 = copy.deepcopy(sol)
        del s27["summary"]["policy"]
        case("thiếu trường chính sách (định dạng 2)", "policy_fields", inst, s27)
        s28 = copy.deepcopy(sol)
        s28["summary"]["final_reassign_vehicle"] = s28["summary"].get("final_reassign_vehicle", 0) + 1
        case("sai bộ đếm so với lúc nhận", "policy_counter", inst, s28)
        got = run(inst, sol, expect_policy="fully_flexible")
        results.append(("kịch bản đúng chính sách", "không lỗi", sorted(got), not got))

    width = max(len(r[0]) for r in results)
    bad = 0
    for name, expect, got, ok in results:
        bad += not ok
        print(f"{'OK ' if ok else 'SAI'} {name:<{width}}  mong đợi: {expect:<14} bộ kiểm tra báo: {got}")
    print(f"\n{len(results) - bad}/{len(results)} ca đạt")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2], int(sys.argv[3]) if len(sys.argv) > 3 else 40))
