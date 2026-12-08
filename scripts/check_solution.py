#!/usr/bin/env python3
"""A6: bộ kiểm tra lời giải độc lập cho CP-HLNS.

Đọc tệp instance gốc (JSON của bộ sinh Solomon hoặc RawInput 9 cột) và tệp lời giải do `vrp --run ... out=` xuất ra.
Tự tính lại mọi thứ từ toạ độ, tốc độ và mốc giờ được ghi; không dùng lại bất kỳ hàm hay giá trị đệm nào của solver.

Kiểm tra:
  * lịch từng chuyến vật lý (ghép phần đã thực thi với phần dư của xe tải đang chạy): thời gian di chuyển d/v,
    giờ bắt đầu phục vụ >= giờ đến và >= e_i, <= l_i, giờ về kho, sức chứa, quyền phục vụ bằng drone,
    endurance L^D, hạn giữ hàng L^W (từ lúc phục vụ xong đến lúc về kho), turnaround giữa hai chuyến, kết thúc trước T;
  * mỗi đơn được quyết định đúng một lần, ở lần họp đầu tiên sau khi xuất hiện; đơn nhận được phục vụ đúng một lần,
    không sớm hơn lúc được quyết định; đơn từ chối hoặc chưa xuất hiện không được phục vụ;
  * kế hoạch của mỗi lần họp phủ đúng tập đơn đã nhận và tự nó khả thi;
  * không sửa quá khứ: phần kế hoạch đã thực thi (hoặc bị khoá) trước lần họp kế tiếp phải giữ nguyên trong lời giải cuối.
    Phạm vi khoá: drone đã cất cánh giữ nguyên cả chuyến; xe tải đang chạy giữ nguyên các điểm dừng đến hết điểm v
    (điểm đầu tiên chưa phục vụ xong, kể cả việc phục vụ tại v);
  * doanh thu, chi phí, lợi nhuận tính lại khớp với số solver báo.

Quy ước: thời gian di chuyển = khoảng cách Euclid / tốc độ (số thực), chi phí = hệ số chi phí x khoảng cách Euclid.

Dùng:  python3 check_solution.py <instance.json> <solution.json> [--json report.json]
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


def physical_trips(lane):
    """Ghép các mảnh của một làn xe thành chuyến vật lý: mảnh không về kho nối với mảnh kế tiếp bắt đầu tại điểm dừng cuối của nó."""
    out = []
    for piece in lane["trips"]:
        if out and out[-1]["_open_end"]:
            prev = out[-1]
            last_node = prev["stops"][-1] + 1 if prev["stops"] else prev["start_node"]
            if piece["start_node"] != last_node:
                raise ValueError(f"mảnh chuyến không liên tục: kết thúc ở nút {last_node}, mảnh sau bắt đầu ở nút {piece['start_node']}")
            prev["stops"] = prev["stops"] + piece["stops"]
            prev["service_starts"] = prev["service_starts"] + piece["service_starts"]
            prev["arrivals"] = prev["arrivals"] + piece.get("arrivals", [])
            prev["return"] = piece["return"]
            prev["_open_end"] = not piece["returns_to_depot"]
            prev["_pieces"] += 1
            prev["_resume_departs"].append(piece["depart"])
            continue
        if piece["start_node"] != 0:
            raise ValueError(f"chuyến bắt đầu ở nút {piece['start_node']} mà không có phần đã thực thi đứng trước")
        out.append({
            "stops": list(piece["stops"]), "service_starts": list(piece["service_starts"]), "arrivals": list(piece.get("arrivals", [])),
            "depart": piece["depart"],
            "return": piece["return"], "_open_end": not piece["returns_to_depot"], "_pieces": 1, "_resume_departs": [],
        })
    for t in out:
        if t["_open_end"]:
            raise ValueError("chuyến kết thúc mà không về kho")
    return out


def check_lanes(rep, lanes, where_prefix, decided_at=None):
    """Kiểm khả thi mọi chuyến vật lý của một kế hoạch. Trả (tập đơn được phục vụ kèm số lần, tổng chi phí, các chuyến theo xe)."""
    inst = rep.inst
    served = {}
    cost = 0.0
    by_vehicle = {}
    for lane in lanes:
        mode = lane["mode"]
        m = inst.mode[mode]
        vname = f"{mode}{lane['index']}"
        if lane["index"] >= m["count"]:
            rep.err(where_prefix + vname, "fleet", f"xe {vname} vượt số xe {m['count']}")
        try:
            trips = physical_trips(lane)
        except ValueError as ex:
            rep.err(where_prefix + vname, "continuity", str(ex))
            continue
        by_vehicle[vname] = trips
        prev_return = None
        for k, t in enumerate(trips):
            w = f"{where_prefix}{vname}/trip{k}"
            if len(t["service_starts"]) != len(t["stops"]):
                rep.err(w, "schedule", "số mốc giờ phục vụ khác số điểm dừng")
                continue
            if prev_return is not None and prev_return > 0 and t["depart"] < prev_return + m["turnaround"] - TOL:
                rep.err(w, "turnaround", "khởi hành trước khi xong turnaround", t["depart"], prev_return + m["turnaround"])
            if t["depart"] < -TOL:
                rep.err(w, "schedule", "khởi hành trước 0", t["depart"])
            node, clock, load, dist = 0, t["depart"], 0.0, 0.0
            done_times = []
            for i, (req, start) in enumerate(zip(t["stops"], t["service_starts"])):
                if not (0 <= req < inst.n):
                    rep.err(w, "request", f"mã yêu cầu không hợp lệ {req}")
                    break
                served[req] = served.get(req, 0) + 1
                if mode == "drone" and not inst.drone_ok[req]:
                    rep.err(w, "drone_eligibility", "drone phục vụ đơn không được phép", req=req)
                leg = inst.dist(node, req + 1)
                dist += leg
                arrival = clock + leg / m["speed"]
                if start < arrival - TOL * max(1.0, arrival):
                    rep.err(w, "travel_time", "bắt đầu phục vụ trước khi đến nơi", start, arrival, req=req)
                if start < inst.e[req] - TOL * max(1.0, inst.e[req]):
                    rep.err(w, "time_window", "bắt đầu phục vụ trước e_i", start, inst.e[req], req=req)
                if start > inst.l[req] + TOL * max(1.0, inst.l[req]):
                    rep.err(w, "time_window", "bắt đầu phục vụ sau l_i", start, inst.l[req], req=req)
                if decided_at is not None and req in decided_at and start < decided_at[req] - TOL * max(1.0, decided_at[req]):
                    rep.err(w, "decision_time", "phục vụ trước khi đơn được quyết định nhận", start, decided_at[req], req=req)
                load += inst.q[req]
                if load > m["cap"] + TOL * max(1.0, m["cap"]):
                    rep.err(w, "capacity", "vượt sức chứa", load, m["cap"], req=req)
                clock = max(start, arrival) + inst.s[req]
                done_times.append((req, start + inst.s[req]))
                node = req + 1
            back = inst.dist(node, 0)
            dist += back
            ret_min = clock + back / m["speed"]
            ret = t["return"]
            if ret < ret_min - TOL * max(1.0, ret_min):
                rep.err(w, "travel_time", "giờ về kho sớm hơn thời gian di chuyển cho phép", ret, ret_min)
            ret = max(ret, ret_min)
            if ret > inst.T + TOL * max(1.0, inst.T):
                rep.err(w, "horizon", "về kho sau T", ret, inst.T)
            if ret - t["depart"] > m["endurance"] + TOL * max(1.0, m["endurance"]):
                rep.err(w, "endurance", "thời lượng chuyến vượt L^D", ret - t["depart"], m["endurance"])
            for req, done in done_times:
                if ret - done > inst.LW + TOL * max(1.0, inst.LW):
                    rep.err(w, "max_wait", "hàng giữ trên xe quá L^W", ret - done, inst.LW, req=req)
            cost += m["cost"] * dist
            prev_return = ret
    return served, cost, by_vehicle


def locked_part(trip, mode, t_next, inst):
    """Phần chuyến (trong kế hoạch lần họp h) đã thực thi hoặc bị khoá tại lần họp kế tiếp t_next. None nếu chưa khởi hành."""
    if not trip["depart"] < t_next - TOL * max(1.0, t_next):
        return None
    if mode == "drone":
        return trip["stops"], trip["service_starts"]
    # Điểm v: điểm dừng đầu tiên chưa phục vụ xong tại t_next. Nếu tại t_next xe vẫn còn đứng ở điểm dừng trước đó
    # (đã phục vụ xong nhưng chưa rời đi, kể cả rời đúng lúc t_next) thì xe chưa đi vào cung tới v: phần khoá dừng ở điểm trước.
    tol = 1e-9 * max(1.0, t_next)
    k = next((i for i, (r, st) in enumerate(zip(trip["stops"], trip["service_starts"])) if st + inst.s[r] > t_next + tol), None)
    if k is None:
        return trip["stops"], trip["service_starts"]
    if k > 0 and len(trip["arrivals"]) == len(trip["stops"]):
        leave_prev = trip["arrivals"][k] - inst.dist(trip["stops"][k - 1] + 1, trip["stops"][k] + 1) / inst.mode[mode]["speed"]
        if leave_prev >= t_next - tol:
            return trip["stops"][:k], trip["service_starts"][:k]
    return trip["stops"][: k + 1], trip["service_starts"][: k + 1]


def check(instance_path, solution_path):
    inst = Instance(instance_path)
    with open(solution_path) as f:
        sol = json.load(f)
    rep = Report(inst)
    summary = sol.get("summary", {})
    epochs = sol["epochs"]
    times = [e["t"] for e in epochs]

    # Quyết định nhận / từ chối: mỗi đơn đã xuất hiện trước hoặc tại T được quyết định đúng một lần, ở lần họp đầu tiên t_h >= t^rel.
    decided_at, accepted, rejected = {}, set(), set()
    for h, e in enumerate(epochs):
        for kind, ids in (("accepted", e["accepted"]), ("rejected", e["rejected"])):
            for i in ids:
                if i in decided_at:
                    rep.err(f"epoch{h}", "decision", "đơn được quyết định hai lần", req=i)
                decided_at[i] = e["t"]
                (accepted if kind == "accepted" else rejected).add(i)
                prev_t = times[h - 1] if h > 0 else -math.inf
                # t_{h-1} < t^rel_i <= t_h (đơn xuất hiện đúng tại t_{h-1} phải được quyết định ở lần họp h-1)
                after_prev = h == 0 or inst.rel[i] > prev_t + 1e-9 * max(1.0, abs(prev_t))
                if not (after_prev and inst.rel[i] <= e["t"] + 1e-9 * max(1.0, e["t"])):
                    rep.err(f"epoch{h}", "decision", "đơn không được quyết định ở lần họp đầu tiên sau khi xuất hiện", inst.rel[i], e["t"], req=i)
    for i in range(inst.n):
        if inst.rel[i] <= times[-1] + TOL and i not in decided_at:
            rep.err("final", "decision", "đơn đã xuất hiện nhưng không được quyết định", req=i)

    # Kế hoạch từng lần họp: khả thi, phủ đúng tập đơn đã nhận tới lúc đó.
    plans = sol.get("plans") or []
    if len(plans) != len(epochs):
        rep.err("plans", "export", f"số kế hoạch ({len(plans)}) khác số lần họp ({len(epochs)})")
    acc_so_far = set()
    plan_trips = []
    for h, plan in enumerate(plans):
        acc_so_far |= set(epochs[h]["accepted"]) if h < len(epochs) else set()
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

    # Không sửa quá khứ: phần đã thực thi / bị khoá trước lần họp kế tiếp phải giữ nguyên trong lời giải cuối.
    for h in range(min(len(plan_trips), len(times)) - 1):
        t_next = times[h + 1]
        for vname, trips in plan_trips[h].items():
            mode = "drone" if vname.startswith("drone") else "truck"
            fin = final_trips.get(vname, [])
            for k, trip in enumerate(trips):
                part = locked_part(trip, mode, t_next, inst)
                if part is None:
                    continue
                stops, starts = part
                match = [ft for ft in fin if close_enough(ft["depart"], trip["depart"])]
                if not match:
                    rep.err(f"plan{h}/{vname}/trip{k}", "past_modified", "chuyến đã khởi hành trước lần họp kế tiếp không còn trong lời giải cuối", trip["depart"])
                    continue
                ft = match[0]
                same = ft["stops"][: len(stops)] == stops and all(close_enough(a, b) for a, b in zip(ft["service_starts"], starts))
                if mode == "drone":
                    same = same and ft["stops"] == stops
                if not same:
                    rep.err(f"plan{h}/{vname}/trip{k}", "past_modified",
                            f"phần đã thực thi hoặc bị khoá tại t={t_next} bị thay đổi: {stops} thành {ft['stops'][:len(stops)]}")

    value = sum(inst.v[i] for i in served)
    rec = {"value": value, "cost": cost, "profit": value - cost}
    for k in ("value", "cost", "profit"):
        if k in summary and not close_enough(summary[k], rec[k]):
            rep.err("final", "objective", f"{k} solver báo khác giá trị tính lại", summary[k], rec[k])
    return rep, rec


def main(argv):
    if len(argv) < 3:
        print(__doc__)
        return 2
    try:
        rep, rec = check(argv[1], argv[2])
    except (OSError, ValueError, KeyError, json.JSONDecodeError) as ex:
        out = {"ok": False, "errors": [{"where": "input", "constraint": "read", "detail": str(ex)}]}
        print(json.dumps(out, ensure_ascii=False))
        return 2
    out = {"ok": not rep.errors, "n_errors": len(rep.errors), "recomputed": rec, "errors": rep.errors[:200]}
    if "--json" in argv:
        with open(argv[argv.index("--json") + 1], "w") as f:
            json.dump(out, f, ensure_ascii=False, indent=1)
    print(json.dumps({k: out[k] for k in ("ok", "n_errors", "recomputed")} | {"first_errors": rep.errors[:5]}, ensure_ascii=False))
    return 0 if out["ok"] else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
