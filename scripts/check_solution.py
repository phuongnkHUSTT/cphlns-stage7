#!/usr/bin/env python3
"""A6: bộ kiểm tra lời giải độc lập cho CP-HLNS.

Đọc tệp instance gốc (JSON của bộ sinh Solomon hoặc RawInput 9 cột) và tệp lời giải do `vrp --run ... out=` xuất ra.
Tự tính lại mọi thứ từ toạ độ, tốc độ và mốc giờ được ghi; không dùng lại bất kỳ hàm hay giá trị đệm nào của solver.

Kiểm tra:
  * lưới quyết định: tự dựng lưới kỳ vọng 0, Δ, 2Δ, ..., T (luôn có T) và đối chiếu với các lần họp được xuất ra;
  * phương tiện: mỗi (loại, chỉ số) hợp lệ và xuất hiện đúng một lần trong mỗi kế hoạch;
  * lịch từng chuyến vật lý (ghép phần đã thực thi với phần dư của xe tải đang chạy): thời gian di chuyển d/v,
    giờ bắt đầu phục vụ >= giờ đến và >= e_i, <= l_i, giờ về kho, sức chứa, quyền phục vụ bằng drone,
    endurance L^D, hạn giữ hàng L^W (từ lúc phục vụ xong đến lúc về kho), turnaround giữa hai chuyến, kết thúc trước T;
  * mỗi đơn được quyết định đúng một lần, ở lần họp đầu tiên sau khi xuất hiện; đơn nhận được phục vụ đúng một lần,
    không sớm hơn lúc được quyết định; đơn từ chối hoặc chưa xuất hiện không được phục vụ;
  * kế hoạch của mỗi lần họp phủ đúng tập đơn đã nhận và tự nó khả thi;
  * giờ đến từng điểm = giờ rời điểm trước + d/v; giờ rời phần dư của chuyến bị tách >= giờ phục vụ xong tại điểm tách;
    giờ về kho = giờ rời điểm cuối + d/v;
  * không sửa quá khứ: phần kế hoạch đã thực thi (hoặc bị khoá) trước lần họp kế tiếp phải giữ nguyên (điểm dừng, giờ khởi
    hành, giờ đến, giờ phục vụ; giờ về kho nếu cả chuyến đã khoá) ở kế hoạch lần họp kế tiếp và ở lời giải cuối;
    lời giải cuối phải trùng kế hoạch của lần họp cuối; kiểm chiều ngược để không tạo hoạt động trong quá khứ;
    Phạm vi khoá: drone đã cất cánh giữ nguyên cả chuyến; xe tải đang chạy giữ nguyên các điểm dừng đến hết điểm v
    (điểm đầu tiên chưa phục vụ xong, kể cả việc phục vụ tại v);
  * doanh thu, chi phí, lợi nhuận tính lại khớp với số solver báo (bắt buộc có đủ ba trường);
  * ánh xạ chỉ số nội bộ -> ID gốc (source_ids) khớp thứ tự yêu cầu trong tệp instance.

Quy ước: thời gian di chuyển = khoảng cách Euclid / tốc độ (số thực), chi phí = hệ số chi phí x khoảng cách Euclid.

Dùng:  python3 check_solution.py <instance.json> <solution.json> [--json report.json] [--delta GIÂY] [--legacy-h H]
        [--expect-policy fully_flexible|mode_fixed|vehicle_fixed]
  --delta     Δ đã ghi đè bằng dòng lệnh khi chạy solver (mặc định: Δ của tệp instance)
  --legacy-h  số khoảng H của lưới cũ t_h = hT/H, chỉ dùng khi tệp instance không có Δ (mặc định 40)
  --expect-policy  chính sách cam kết theo kịch bản (rc7); khác chính sách solver khai là lỗi, và kiểm theo chính sách này
Mã thoát 0 nếu không có lỗi, 1 nếu có lỗi, 2 nếu không đọc được đầu vào.
"""
import json
import math
import sys

TOL = 1e-6
# Giá trị mặc định của mô hình khi tệp RawInput cũ thiếu trường (đặc tả Problem.pdf / config.rs của bản gốc).
LEGACY_DEFAULTS = {"truck_cost": 1.0, "drone_cost": 0.4, "truck_turnaround": 60.0, "drone_turnaround": 30.0, "max_wait": 3600.0}


def close_enough(a, b):
    return abs(a - b) <= TOL * max(1.0, abs(a), abs(b))


class Instance:
    """Dữ liệu instance, chỉ số nội bộ i = vị trí thứ i trong mảng requests của tệp."""

    def __init__(self, path):
        with open(path) as f:
            raw = json.load(f)
        reqs = raw.get("requests", [])
        if "fleets" in raw or (reqs and isinstance(reqs[0], dict)):
            self._from_generator(raw)
        else:
            self._from_legacy(raw)
        self.n = len(self.x)

    def _from_generator(self, raw):
        dx, dy = raw.get("depot", {}).get("x_m", 0.0), raw.get("depot", {}).get("y_m", 0.0)
        self.x, self.y, self.q, self.drone_ok, self.rel, self.e, self.l, self.v, self.s, self.ids = ([] for _ in range(10))
        for r in raw["requests"]:
            self.ids.append(r["id"])
            self.x.append(r["x_m"] - dx)
            self.y.append(r["y_m"] - dy)
            self.q.append(r["demand_kg"])
            self.drone_ok.append(bool(r["drone_eligible"]))
            self.rel.append(r["release_s"])
            self.e.append(r["earliest_s"])
            self.l.append(r["latest_s"])
            self.v.append(r["value"])
            self.s.append(r["service_s"])
        fl = raw["fleets"]
        self.mode = {}
        for m in ("truck", "drone"):
            f = fl[m]
            end = f.get("endurance_s")
            self.mode[m] = {
                "speed": f["speed_mps"], "cap": f["capacity_kg"], "cost": f["cost_per_m"], "turnaround": f["turnaround_s"],
                "endurance": math.inf if end is None else end, "count": f["count"],
            }
        self.T = raw["horizon_s"]
        self.LW = raw.get("pickup_to_depot_limit_s", LEGACY_DEFAULTS["max_wait"])
        self.delta = raw.get("decision_interval_s")
        self.generator = True

    def _from_legacy(self, raw):
        rows = raw["requests"]
        for i, r in enumerate(rows):
            if len(r) != 9:
                raise ValueError(f"yêu cầu {i}: bộ kiểm tra chỉ nhận tệp 9 cột (có v_i, s_i); tệp có {len(r)} cột")
        self.ids = list(range(len(rows)))
        self.x, self.y, self.q = [r[0] for r in rows], [r[1] for r in rows], [r[2] for r in rows]
        self.drone_ok = [r[3] != 0 for r in rows]
        self.rel, self.e, self.l, self.v, self.s = ([r[k] for r in rows] for k in (4, 5, 6, 7, 8))
        d = LEGACY_DEFAULTS

        def g(key, default):
            return raw[key] if raw.get(key) is not None else default

        self.mode = {
            "truck": {"speed": raw["truck_vel"], "cap": raw["truck_cap"], "cost": g("truck_cost_coeff", d["truck_cost"]),
                      "turnaround": g("truck_turnaround", d["truck_turnaround"]), "endurance": math.inf, "count": raw["truck_num"]},
            "drone": {"speed": raw["drone_vel"], "cap": raw["drone_cap"], "cost": g("drone_cost_coeff", d["drone_cost"]),
                      "turnaround": g("drone_turnaround", d["drone_turnaround"]), "endurance": g("drone_lim", math.inf), "count": raw["drone_num"]},
        }
        self.T = raw["close"] if raw.get("close") is not None else max(max(self.l), max(self.rel))
        self.LW = raw["max_wait"] if raw.get("max_wait") is not None else d["max_wait"]
        self.delta = raw.get("decision_interval")
        self.generator = False

    def xy(self, node):
        """Nút 0 là kho (gốc toạ độ), nút i + 1 là yêu cầu i."""
        return (0.0, 0.0) if node == 0 else (self.x[node - 1], self.y[node - 1])

    def dist(self, a, b):
        (x1, y1), (x2, y2) = self.xy(a), self.xy(b)
        return math.hypot(x1 - x2, y1 - y2)


class Report:
    def __init__(self, inst):
        self.inst = inst
        self.errors = []

    def err(self, where, constraint, detail, actual=None, limit=None, req=None):
        e = {"where": where, "constraint": constraint, "detail": detail}
        if req is not None:
            e["request"] = self.inst.ids[req]
        if actual is not None:
            e["actual"] = actual
        if limit is not None:
            e["limit"] = limit
        self.errors.append(e)


def decision_grid(T, delta):
    """Lưới kỳ vọng 0, Δ, 2Δ, ... (< T) và luôn kết thúc đúng một lần tại T (cùng quy tắc với đặc tả A3)."""
    out, k = [], 0
    while k * delta < T - 1e-9 * max(1.0, T):
        out.append(k * delta)
        k += 1
    out.append(T)
    return out


def legacy_grid(T, H):
    H = max(1, H)
    return [T * h / H for h in range(H + 1)]


def physical_trips(lane):
    """Ghép các mảnh của một làn xe thành chuyến vật lý (mảnh không về kho nối với mảnh kế tiếp bắt đầu tại điểm dừng cuối của nó).
    Mỗi chuyến vật lý giữ danh sách mảnh để kiểm giờ rời của từng mảnh."""
    out = []
    for piece in lane["trips"]:
        if out and out[-1]["_open_end"]:
            prev = out[-1]
            last_node = prev["stops"][-1] + 1 if prev["stops"] else 0
            if piece["start_node"] != last_node:
                raise ValueError(f"mảnh chuyến không liên tục: kết thúc ở nút {last_node}, mảnh sau bắt đầu ở nút {piece['start_node']}")
            prev["stops"] = prev["stops"] + list(piece["stops"])
            prev["service_starts"] = prev["service_starts"] + list(piece["service_starts"])
            prev["arrivals"] = prev["arrivals"] + list(piece.get("arrivals", []))
            prev["return"] = piece["return"]
            prev["_open_end"] = not piece["returns_to_depot"]
            prev["_pieces"].append(piece)
            continue
        if piece["start_node"] != 0:
            raise ValueError(f"chuyến bắt đầu ở nút {piece['start_node']} mà không có phần đã thực thi đứng trước")
        out.append({
            "stops": list(piece["stops"]), "service_starts": list(piece["service_starts"]), "arrivals": list(piece.get("arrivals", [])),
            "depart": piece["depart"], "return": piece["return"], "_open_end": not piece["returns_to_depot"], "_pieces": [piece],
        })
    for t in out:
        if t["_open_end"]:
            raise ValueError("chuyến kết thúc mà không về kho")
    return out


def near(a, b, scale=None):
    return abs(a - b) <= TOL * max(1.0, abs(scale if scale is not None else max(abs(a), abs(b))))


def check_lanes(rep, lanes, where_prefix, decided_at=None):
    """Kiểm khả thi mọi chuyến vật lý của một kế hoạch.
    Trả (số lần phục vụ từng đơn, tổng chi phí, các chuyến vật lý theo xe)."""
    inst = rep.inst
    served, cost, by_vehicle = {}, 0.0, {}
    seen = set()
    for lane in lanes:
        mode = lane.get("mode")
        if mode not in inst.mode:
            rep.err(where_prefix + str(mode), "fleet", f"loại phương tiện không hợp lệ {mode!r}")
            continue
        m = inst.mode[mode]
        idx = lane.get("index")
        if not isinstance(idx, int) or isinstance(idx, bool) or idx < 0 or idx >= m["count"]:
            rep.err(where_prefix + f"{mode}{idx}", "fleet", f"chỉ số xe {idx!r} không hợp lệ (đội {mode} có {m['count']} xe)")
            continue
        vname = f"{mode}{idx}"
        if vname in seen:
            rep.err(where_prefix + vname, "fleet", f"xe {vname} được khai báo nhiều lần")
            continue
        seen.add(vname)
        try:
            trips = physical_trips(lane)
        except (ValueError, KeyError, IndexError) as ex:
            rep.err(where_prefix + vname, "continuity", str(ex))
            continue
        by_vehicle[vname] = trips
        prev_return = None
        for k, t in enumerate(trips):
            w = f"{where_prefix}{vname}/trip{k}"
            if mode == "drone" and len(t["_pieces"]) > 1:
                rep.err(w, "drone_split", "chuyến drone bị tách (drone đã cất cánh phải giữ nguyên cả chuyến)")
            if len(t["service_starts"]) != len(t["stops"]) or len(t["arrivals"]) != len(t["stops"]):
                rep.err(w, "schedule", "số mốc giờ đến / giờ phục vụ khác số điểm dừng")
                continue
            if prev_return is not None and prev_return > 0 and t["depart"] < prev_return + m["turnaround"] - TOL * max(1.0, prev_return):
                rep.err(w, "turnaround", "khởi hành trước khi chuyến trước về kho và xong turnaround", t["depart"], prev_return + m["turnaround"])
            if t["depart"] < -TOL:
                rep.err(w, "schedule", "khởi hành trước 0", t["depart"])
            node, load, dist, i = 0, 0.0, 0.0, 0
            leave = None
            done_times = []
            ok = True
            for pk, piece in enumerate(t["_pieces"]):
                if pk == 0:
                    leave = piece["depart"]
                else:
                    # phần dư rời điểm tách v không sớm hơn lúc phục vụ xong v
                    if piece["depart"] < leave - TOL * max(1.0, leave):
                        rep.err(w, "split_departure", f"mảnh {pk} rời điểm tách trước khi phục vụ xong", piece["depart"], leave)
                    leave = max(leave, piece["depart"])
                for _ in piece["stops"]:
                    req, start, arr = t["stops"][i], t["service_starts"][i], t["arrivals"][i]
                    i += 1
                    if not (isinstance(req, int) and 0 <= req < inst.n):
                        rep.err(w, "request", f"mã yêu cầu không hợp lệ {req!r}")
                        ok = False
                        break
                    served[req] = served.get(req, 0) + 1
                    if mode == "drone" and not inst.drone_ok[req]:
                        rep.err(w, "drone_eligibility", "drone phục vụ đơn không được phép", req=req)
                    leg = inst.dist(node, req + 1)
                    dist += leg
                    expected = leave + leg / m["speed"]
                    if not near(arr, expected):
                        rep.err(w, "travel_time", "giờ đến khác giờ rời điểm trước + d/v", arr, expected, req=req)
                    if start < max(arr, expected) - TOL * max(1.0, start):
                        rep.err(w, "travel_time", "bắt đầu phục vụ trước khi đến nơi", start, max(arr, expected), req=req)
                    if start < inst.e[req] - TOL * max(1.0, inst.e[req]):
                        rep.err(w, "time_window", "bắt đầu phục vụ trước e_i", start, inst.e[req], req=req)
                    if start > inst.l[req] + TOL * max(1.0, inst.l[req]):
                        rep.err(w, "time_window", "bắt đầu phục vụ sau l_i", start, inst.l[req], req=req)
                    if decided_at is not None and req in decided_at and start < decided_at[req] - TOL * max(1.0, decided_at[req]):
                        rep.err(w, "decision_time", "phục vụ trước khi đơn được quyết định nhận", start, decided_at[req], req=req)
                    load += inst.q[req]
                    if load > m["cap"] + TOL * max(1.0, m["cap"]):
                        rep.err(w, "capacity", "vượt sức chứa", load, m["cap"], req=req)
                    leave = max(start, arr, expected) + inst.s[req]
                    done_times.append((req, start + inst.s[req]))
                    node = req + 1
                if not ok:
                    break
            if not ok:
                continue
            back = inst.dist(node, 0)
            dist += back
            ret_expected = leave + back / m["speed"]
            ret = t["return"]
            if not near(ret, ret_expected):
                rep.err(w, "travel_time", "giờ về kho khác giờ rời điểm cuối + d/v", ret, ret_expected)
            ret = max(ret, ret_expected)
            if ret > inst.T + TOL * max(1.0, inst.T):
                rep.err(w, "horizon", "về kho sau T", ret, inst.T)
            if ret - t["depart"] > m["endurance"] + TOL * max(1.0, m["endurance"]):
                rep.err(w, "endurance", "thời lượng chuyến vượt L^D", ret - t["depart"], m["endurance"])
            for req, done in done_times:
                if ret - done > inst.LW + TOL * max(1.0, inst.LW):
                    rep.err(w, "max_wait", "hàng giữ trên xe quá L^W", ret - done, inst.LW, req=req)
            cost += m["cost"] * dist
            prev_return = ret
    for mode, m in inst.mode.items():
        for idx in range(m["count"]):
            if f"{mode}{idx}" not in seen:
                rep.err(where_prefix + f"{mode}{idx}", "fleet", f"thiếu phương tiện {mode}{idx} trong kế hoạch")
    return served, cost, by_vehicle


def locked_part(trip, mode, t_next, inst):
    """Phần chuyến đã thực thi hoặc bị khoá tại lần họp t_next: (số điểm dừng bị khoá, cả chuyến bị khoá?). None nếu chưa khởi hành.
    Drone đã cất cánh: cả chuyến. Xe tải: các điểm dừng đến hết điểm v (điểm đầu tiên chưa phục vụ xong); nếu tại t_next xe còn
    đứng ở điểm trước (đã phục vụ xong nhưng chưa rời đi, kể cả rời đúng lúc t_next) thì chưa đi vào cung tới v."""
    if not trip["depart"] < t_next - TOL * max(1.0, t_next):
        return None
    n = len(trip["stops"])
    if mode == "drone":
        return n, True
    tol = 1e-9 * max(1.0, t_next)
    k = next((i for i, (r, st) in enumerate(zip(trip["stops"], trip["service_starts"])) if st + inst.s[r] > t_next + tol), None)
    if k is None:
        # mọi điểm đã phục vụ xong: chặng về kho đã bắt đầu (hoặc xe đã về) thì cả chuyến bị khoá
        last_end = trip["service_starts"][-1] + inst.s[trip["stops"][-1]] if n else trip["depart"]
        return n, last_end < t_next - tol or trip["return"] <= t_next + tol
    if k > 0 and len(trip["arrivals"]) == n:
        leave_prev = trip["arrivals"][k] - inst.dist(trip["stops"][k - 1] + 1, trip["stops"][k] + 1) / inst.mode[mode]["speed"]
        if leave_prev >= t_next - tol:
            return k, False
    return k + 1, False


def compare_locked(rep, where, trip, mode, t_next, inst, later_trips, later_name):
    part = locked_part(trip, mode, t_next, inst)
    if part is None:
        return
    nlock, whole = part
    match = [ft for ft in later_trips if near(ft["depart"], trip["depart"])]
    if not match:
        rep.err(where, "past_modified", f"chuyến đã khởi hành trước t={t_next} không còn trong {later_name}", trip["depart"])
        return
    ft = match[0]
    same = (ft["stops"][:nlock] == trip["stops"][:nlock]
            and all(near(a, b) for a, b in zip(ft["service_starts"][:nlock], trip["service_starts"][:nlock]))
            and all(near(a, b) for a, b in zip(ft["arrivals"][:nlock], trip["arrivals"][:nlock])))
    if whole:
        same = same and ft["stops"] == trip["stops"] and near(ft["return"], trip["return"])
    if not same:
        rep.err(where, "past_modified",
                f"phần đã thực thi hoặc bị khoá tại t={t_next} bị thay đổi trong {later_name}: {trip['stops'][:nlock]} thành {ft['stops'][:nlock]}"
                + (f", về kho {trip['return']} thành {ft['return']}" if whole else ""))


def vehicle_of(lanes):
    """Xe (`truck0`, `drone1`, ...) phục vụ từng yêu cầu trong một kế hoạch, kể cả phần đã thực thi."""
    out = {}
    for lane in lanes:
        name = f"{lane.get('mode')}{lane.get('index')}"
        for t in lane.get("trips", []):
            for r in t.get("stops", []):
                out[r] = name
    return out


POLICY_LABELS = ("fully_flexible", "mode_fixed", "vehicle_fixed")
# rc7: trường bắt buộc trong số đo của lời giải định dạng cphlns-solution-2 (rc7 trở đi).
REQUIRED_V2 = ("policy", "jcar_mode", "policy_violations", "plan_reassign_vehicle", "plan_truck_to_drone", "plan_drone_to_truck",
               "final_reassign_vehicle", "final_truck_to_drone", "final_drone_to_truck")


def check_policy(rep, summary, epochs, plans, final, expect_policy=None, fmt=None):
    """rc6: chính sách cam kết. Phương tiện được gán = xe phục vụ đơn trong kế hoạch công bố của lần họp đơn được nhận.
    Vehicle-fixed: mọi kế hoạch sau và lời giải cuối giữ đúng xe đó; Mode-fixed: giữ đúng loại xe. Đồng thời tính lại độc lập các
    bộ đếm tái phân công giữa hai kế hoạch công bố liên tiếp và so với số solver báo (nếu có)."""
    if fmt == "cphlns-solution-2" or expect_policy is not None:
        for k in REQUIRED_V2:
            if k not in summary:
                rep.err("summary", "policy_fields", f"thiếu trường bắt buộc {k}")
        if summary.get("policy_violations", 0) != 0:
            rep.err("summary", "policy", "solver báo vi phạm chính sách cam kết", summary.get("policy_violations"), 0)
    policy = summary.get("policy", "fully_flexible")
    if expect_policy is not None:
        # Chính sách kỳ vọng lấy từ kịch bản, không tin chính sách solver tự khai; kiểm theo chính sách kỳ vọng.
        if policy != expect_policy:
            rep.err("summary", "policy_expected", f"solver khai chính sách {policy!r}, kịch bản yêu cầu {expect_policy!r}")
        policy = expect_policy
    if policy not in POLICY_LABELS:
        rep.err("summary", "policy", f"chính sách cam kết không hợp lệ {policy!r}")
        return
    maps = [vehicle_of(p["lanes"]) for p in plans]
    home = {}
    counts = {"plan_reassign_vehicle": 0, "plan_truck_to_drone": 0, "plan_drone_to_truck": 0}
    for h, vm in enumerate(maps):
        if h < len(epochs):
            for i in epochs[h]["accepted"]:
                if i in vm:
                    home[i] = vm[i]
        if h > 0:
            prev = maps[h - 1]
            for i, name in vm.items():
                if i in prev and prev[i] != name:
                    a, b = prev[i].rstrip("0123456789"), name.rstrip("0123456789")
                    key = "plan_reassign_vehicle" if a == b else ("plan_truck_to_drone" if a == "truck" else "plan_drone_to_truck")
                    counts[key] += 1
    final_map = vehicle_of(final["lanes"])
    stages = [(f"plan{h}", vm) for h, vm in enumerate(maps)] + [("final", final_map)]
    # rc7: tính lại độc lập bộ đếm "kế hoạch cuối so với phương tiện được gán".
    for i, h in home.items():
        if i in final_map and final_map[i] != h:
            a, b = h.rstrip("0123456789"), final_map[i].rstrip("0123456789")
            key = "final_reassign_vehicle" if a == b else ("final_truck_to_drone" if a == "truck" else "final_drone_to_truck")
            counts[key] = counts.get(key, 0) + 1
    for key in ("final_reassign_vehicle", "final_truck_to_drone", "final_drone_to_truck"):
        counts.setdefault(key, 0)
    if policy != "fully_flexible":
        for where, vm in stages:
            for i, h in home.items():
                if i not in vm:
                    continue
                ok = vm[i] == h if policy == "vehicle_fixed" else vm[i].rstrip("0123456789") == h.rstrip("0123456789")
                if not ok:
                    rep.err(where, "policy", f"{policy}: cam kết được gán {h} nhưng nằm trên {vm[i]}", req=i)
    for k, v in counts.items():
        if k in summary and summary[k] != v:
            rep.err("summary", "policy_counter", f"{k} solver báo khác giá trị tính lại", summary[k], v)


def check(instance_path, solution_path, delta=None, legacy_h=40, expect_policy=None):
    inst = Instance(instance_path)
    with open(solution_path) as f:
        sol = json.load(f)
    rep = Report(inst)
    summary = sol.get("summary", {})
    epochs = sol.get("epochs") or []
    plans = sol.get("plans") or []
    times = [e["t"] for e in epochs]

    # Ánh xạ ID gốc.
    sids = sol.get("source_ids")
    if inst.generator:
        if sids != inst.ids:
            rep.err("source_ids", "mapping", "source_ids không khớp thứ tự ID trong tệp instance")
    elif sids is not None and sids != inst.ids:
        rep.err("source_ids", "mapping", "source_ids không khớp chỉ số yêu cầu")

    # Lưới quyết định kỳ vọng.
    d = delta if delta is not None else inst.delta
    grid = decision_grid(inst.T, d) if d is not None else legacy_grid(inst.T, legacy_h)
    if len(times) != len(grid) or not all(near(a, b, inst.T) for a, b in zip(times, grid)):
        rep.err("epochs", "decision_grid", f"lưới quyết định xuất ra ({len(times)} mốc, cuối {times[-1] if times else None}) "
                f"khác lưới kỳ vọng ({len(grid)} mốc, cuối {grid[-1]})", len(times), len(grid))

    # Quyết định nhận / từ chối: mỗi đơn xuất hiện trước hoặc tại T được quyết định đúng một lần, ở mốc kỳ vọng đầu tiên >= t^rel.
    decided_at, accepted, rejected = {}, set(), set()
    for h, e in enumerate(epochs):
        for kind, ids in (("accepted", e["accepted"]), ("rejected", e["rejected"])):
            for i in ids:
                if not (isinstance(i, int) and 0 <= i < inst.n):
                    rep.err(f"epoch{h}", "decision", f"mã yêu cầu không hợp lệ {i!r}")
                    continue
                if i in decided_at:
                    rep.err(f"epoch{h}", "decision", "đơn được quyết định hai lần", req=i)
                decided_at[i] = e["t"]
                (accepted if kind == "accepted" else rejected).add(i)
    for i in range(inst.n):
        if inst.rel[i] <= inst.T + 1e-9 * max(1.0, inst.T):
            due = next((t for t in grid if inst.rel[i] <= t + 1e-9 * max(1.0, t)), None)
            if i not in decided_at:
                rep.err("final", "decision", "đơn xuất hiện trước hoặc tại T nhưng không được quyết định", req=i)
            elif due is not None and not near(decided_at[i], due, inst.T):
                rep.err("decision", "decision", "đơn không được quyết định ở lần họp đầu tiên sau khi xuất hiện", decided_at[i], due, req=i)
        elif i in decided_at:
            rep.err("decision", "decision", "đơn xuất hiện sau T nhưng lại được quyết định", req=i)

    # Kế hoạch từng lần họp: khả thi, phủ đúng tập đơn đã nhận tới lúc đó.
    if len(plans) != len(epochs):
        rep.err("plans", "export", f"số kế hoạch ({len(plans)}) khác số lần họp ({len(epochs)})")
    acc_so_far = set()
    plan_trips = []
    for h, plan in enumerate(plans):
        if h < len(epochs):
            acc_so_far |= set(epochs[h]["accepted"])
            if not near(plan.get("t", math.nan), epochs[h]["t"], inst.T):
                rep.err(f"plan{h}", "export", "mốc của kế hoạch khác mốc của lần họp")
        served_h, _, by_vehicle = check_lanes(rep, plan["lanes"], f"plan{h}/", decided_at)
        plan_trips.append(by_vehicle)
        for i, c in served_h.items():
            if c > 1:
                rep.err(f"plan{h}", "duplicate", "đơn xuất hiện nhiều lần trong kế hoạch", c, 1, req=i)
            if i not in acc_so_far:
                rep.err(f"plan{h}", "admission", "kế hoạch phục vụ đơn chưa được nhận", req=i)
        for i in acc_so_far - set(served_h):
            rep.err(f"plan{h}", "commitment", "cam kết bị rơi khỏi kế hoạch", req=i)

    # Lời giải cuối (lịch đã thực thi).
    final = sol["final"]
    if plans and final["lanes"] != plans[-1]["lanes"]:
        rep.err("final", "continuity", "lời giải cuối khác kế hoạch của lần họp cuối")
    served, cost, final_trips = check_lanes(rep, final["lanes"], "final/", decided_at)
    for i, c in served.items():
        if c != 1:
            rep.err("final", "duplicate", "đơn được phục vụ nhiều lần", c, 1, req=i)
        if i not in accepted:
            rep.err("final", "admission", "phục vụ đơn không được nhận (bị từ chối hoặc chưa xuất hiện)", req=i)
    for i in accepted - set(served):
        rep.err("final", "commitment", "đơn đã nhận nhưng không được phục vụ", req=i)
    classes = final.get("classes")
    if classes:
        for i in accepted:
            if classes[i] not in ("Flexible", "Locked"):
                rep.err("final", "class", f"đơn đã nhận có lớp {classes[i]}", req=i)
        for i in rejected:
            if classes[i] != "Rejected":
                rep.err("final", "class", f"đơn bị từ chối có lớp {classes[i]}", req=i)

    # Không sửa quá khứ: phần đã thực thi / bị khoá tại lần họp kế tiếp phải giữ nguyên ở kế hoạch kế tiếp và ở lời giải cuối.
    for h in range(min(len(plan_trips), len(times)) - 1):
        t_next = times[h + 1]
        for vname, trips in plan_trips[h].items():
            mode = "drone" if vname.startswith("drone") else "truck"
            for k, trip in enumerate(trips):
                w = f"plan{h}/{vname}/trip{k}"
                if h + 1 < len(plan_trips):
                    compare_locked(rep, w, trip, mode, t_next, inst, plan_trips[h + 1].get(vname, []), f"kế hoạch {h + 1}")
                compare_locked(rep, w, trip, mode, t_next, inst, final_trips.get(vname, []), "lời giải cuối")

    # Chiều ngược: kế hoạch mới không được tự tạo quá khứ. Dùng cùng
    # quy ước khoá ở đúng mốc quyết định như chiều thuận (không khoá cung
    # bắt đầu đúng mốc). So cả prefix đã thực thi/khoá, không so phần tương lai.
    for h in range(1, min(len(plan_trips), len(times))):
        for vname, trips in plan_trips[h].items():
            mode = "drone" if vname.startswith("drone") else "truck"
            previous = plan_trips[h - 1].get(vname, [])
            for k, trip in enumerate(trips):
                compare_locked(rep, f"plan{h}/{vname}/trip{k}/reverse",
                               trip, mode, times[h], inst, previous,
                               f"kế hoạch trước {h - 1}")

    check_policy(rep, summary, epochs, plans, final, expect_policy, sol.get("format"))

    value = sum(inst.v[i] for i in served)
    rec = {"value": value, "cost": cost, "profit": value - cost}
    for k in ("value", "cost", "profit"):
        if not isinstance(summary.get(k), (int, float)) or isinstance(summary.get(k), bool):
            rep.err("summary", "objective", f"thiếu trường {k} trong số đo solver báo")
        elif not close_enough(summary[k], rec[k]):
            rep.err("final", "objective", f"{k} solver báo khác giá trị tính lại", summary[k], rec[k])
    return rep, rec


def main(argv):
    args = [a for a in argv[1:]]
    opts = {}
    for key in ("--json", "--delta", "--legacy-h", "--expect-policy"):
        if key in args:
            j = args.index(key)
            opts[key] = args[j + 1]
            del args[j:j + 2]
    if len(args) != 2:
        print(__doc__)
        return 2
    try:
        rep, rec = check(args[0], args[1], delta=float(opts["--delta"]) if "--delta" in opts else None,
                         legacy_h=int(opts.get("--legacy-h", 40)), expect_policy=opts.get("--expect-policy"))
    except (OSError, ValueError, KeyError, TypeError, IndexError, json.JSONDecodeError) as ex:
        out = {"ok": False, "n_errors": 1, "errors": [{"where": "input", "constraint": "read", "detail": f"{type(ex).__name__}: {ex}"}]}
        if "--json" in opts:
            with open(opts["--json"], "w") as f:
                json.dump(out, f, ensure_ascii=False, indent=1)
        print(json.dumps(out, ensure_ascii=False))
        return 2
    out = {"ok": not rep.errors, "n_errors": len(rep.errors), "recomputed": rec, "errors": rep.errors[:200]}
    if "--json" in opts:
        with open(opts["--json"], "w") as f:
            json.dump(out, f, ensure_ascii=False, indent=1)
    print(json.dumps({k: out[k] for k in ("ok", "n_errors", "recomputed")} | {"first_errors": rep.errors[:5]}, ensure_ascii=False))
    return 0 if out["ok"] else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
