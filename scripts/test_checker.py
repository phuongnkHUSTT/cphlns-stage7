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


def run(inst_obj, sol_obj):
    with tempfile.TemporaryDirectory() as d:
        ip, sp = os.path.join(d, "i.json"), os.path.join(d, "s.json")
        json.dump(inst_obj, open(ip, "w"))
        json.dump(sol_obj, open(sp, "w"))
        rep, _ = cs.check(ip, sp)
        return {e["constraint"] for e in rep.errors}


def first_trip(lanes, mode=None, min_stops=1):
    for lane in lanes:
        if mode and lane["mode"] != mode:
            continue
        for t in lane["trips"]:
            if t["start_node"] == 0 and t["returns_to_depot"] and len(t["stops"]) >= min_stops:
                return lane, t
    return None, None


def main(ipath, spath):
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

    width = max(len(r[0]) for r in results)
    bad = 0
    for name, expect, got, ok in results:
        bad += not ok
        print(f"{'OK ' if ok else 'SAI'} {name:<{width}}  mong đợi: {expect:<14} bộ kiểm tra báo: {got}")
    print(f"\n{len(results) - bad}/{len(results)} ca đạt")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2]))
