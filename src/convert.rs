//! A5: đọc tệp instance. Nhận hai định dạng:
//! - `RawInput` cũ của solver (mảng `requests` gồm các hàng 7 hoặc 9 cột số);
//! - JSON của bộ sinh Solomon (`requests` là mảng đối tượng `{id, x_m, y_m, demand_kg, …}`, đội xe trong `fleets`).
//!
//! Bộ sinh dùng `⌈d_ij / v_m⌉` khi kiểm khả thi ban đầu; solver và bộ kiểm tra Python cùng dùng `d_ij / v_m` (số thực).
//! Cách của bộ sinh chặt hơn nên không mâu thuẫn. Chi phí tính theo khoảng cách Euclid thực.

use crate::common::RawInput;
use serde_json::Value;
use std::collections::HashSet;
use std::fs;

/// Instance đã đọc: dữ liệu cho solver và ánh xạ chỉ số nội bộ `i` → ID gốc trong tệp (`None` với định dạng cũ).
#[derive(Debug)]
pub struct LoadedInput {
    pub data: RawInput,
    pub source_ids: Option<Vec<i64>>,
}

/// Đọc và kiểm tra một tệp instance ở một trong hai định dạng; lỗi kèm tên tệp và tên trường.
pub fn load_input(path: &str) -> Result<RawInput, String> {
    load_input_full(path).map(|l| l.data)
}

pub fn load_input_full(path: &str) -> Result<LoadedInput, String> {
    let text = fs::read_to_string(path).map_err(|e| format!("{}: {}", path, e))?;
    parse_input(&text).map_err(|e| format!("{}: {}", path, e))
}

pub fn parse_input(text: &str) -> Result<LoadedInput, String> {
    let v: Value = serde_json::from_str(text).map_err(|e| e.to_string())?;
    let generator_format = v.get("requests").and_then(Value::as_array).is_some_and(|a| a.first().is_some_and(Value::is_object)) || v.get("fleets").is_some();
    let loaded = if generator_format {
        from_generator(&v)?
    } else {
        LoadedInput { data: serde_json::from_value(v).map_err(|e| e.to_string())?, source_ids: None }
    };
    loaded.data.validate()?;
    Ok(loaded)
}

fn num(v: &Value, path: &str) -> Result<f64, String> {
    let mut cur = v;
    for key in path.split('.') {
        cur = cur.get(key).ok_or_else(|| format!("thiếu trường `{}`", path))?;
    }
    cur.as_f64().ok_or_else(|| format!("trường `{}` không phải số", path))
}

fn opt_num(v: &Value, path: &str) -> Result<Option<f64>, String> {
    let mut cur = v;
    for key in path.split('.') {
        match cur.get(key) {
            Some(x) => cur = x,
            None => return Ok(None),
        }
    }
    if cur.is_null() {
        Ok(None)
    } else {
        cur.as_f64().map(Some).ok_or_else(|| format!("trường `{}` không phải số", path))
    }
}

fn count(v: &Value, path: &str) -> Result<usize, String> {
    let x = num(v, path)?;
    if x < 0.0 || x.fract() != 0.0 || !x.is_finite() {
        return Err(format!("trường `{}` phải là số nguyên không âm (đang là {})", path, x));
    }
    Ok(x as usize)
}

/// Chuyển JSON của bộ sinh sang `RawInput`; toạ độ được dịch để kho nằm ở gốc (0, 0).
fn from_generator(v: &Value) -> Result<LoadedInput, String> {
    let (dx, dy) = (opt_num(v, "depot.x_m")?.unwrap_or(0.0), opt_num(v, "depot.y_m")?.unwrap_or(0.0));
    let reqs = v.get("requests").and_then(Value::as_array).ok_or("thiếu mảng `requests`")?;
    let mut rows = Vec::with_capacity(reqs.len());
    let mut ids = Vec::with_capacity(reqs.len());
    let mut seen = HashSet::new();
    for (k, r) in reqs.iter().enumerate() {
        let ctx = |e: String| format!("requests[{}]: {}", k, e);
        let id = r.get("id").and_then(Value::as_i64).ok_or_else(|| ctx("thiếu `id` nguyên".into()))?;
        if !seen.insert(id) {
            return Err(ctx(format!("trùng id {}", id)));
        }
        let elig = match r.get("drone_eligible") {
            Some(Value::Bool(b)) => *b,
            Some(x) if x.is_number() => x.as_f64() != Some(0.0),
            _ => return Err(ctx("thiếu `drone_eligible`".into())),
        };
        let row = vec![
            num(r, "x_m").map_err(ctx)? - dx,
            num(r, "y_m").map_err(ctx)? - dy,
            num(r, "demand_kg").map_err(ctx)?,
            if elig { 1.0 } else { 0.0 },
            num(r, "release_s").map_err(ctx)?,
            num(r, "earliest_s").map_err(ctx)?,
            num(r, "latest_s").map_err(ctx)?,
            num(r, "value").map_err(ctx)?,
            num(r, "service_s").map_err(ctx)?,
        ];
        rows.push(row);
        ids.push(id);
    }
    let data = RawInput {
        requests: rows,
        truck_vel: num(v, "fleets.truck.speed_mps")?,
        drone_vel: num(v, "fleets.drone.speed_mps")?,
        truck_cap: num(v, "fleets.truck.capacity_kg")?,
        drone_cap: num(v, "fleets.drone.capacity_kg")?,
        drone_lim: opt_num(v, "fleets.drone.endurance_s")?.unwrap_or(f64::INFINITY),
        truck_num: count(v, "fleets.truck.count")?,
        drone_num: count(v, "fleets.drone.count")?,
        close: Some(num(v, "horizon_s")?),
        truck_cost_coeff: Some(num(v, "fleets.truck.cost_per_m")?),
        drone_cost_coeff: Some(num(v, "fleets.drone.cost_per_m")?),
        truck_turnaround: Some(num(v, "fleets.truck.turnaround_s")?),
        drone_turnaround: Some(num(v, "fleets.drone.turnaround_s")?),
        decision_interval: opt_num(v, "decision_interval_s")?,
        max_wait: opt_num(v, "pickup_to_depot_limit_s")?,
    };
    Ok(LoadedInput { data, source_ids: Some(ids) })
}

#[cfg(test)]
mod tests {
    use super::*;

    fn sample(extra_req: &str) -> String {
        format!(
            r#"{{"horizon_s":14400,"decision_interval_s":600,"pickup_to_depot_limit_s":3600,"depot":{{"id":0,"x_m":100,"y_m":50}},
            "fleets":{{"truck":{{"speed_mps":8.33,"capacity_kg":200,"cost_per_m":0.001,"turnaround_s":60,"endurance_s":null,"count":2}},
                       "drone":{{"speed_mps":22.35,"capacity_kg":2.27,"cost_per_m":0.0004,"turnaround_s":30,"endurance_s":1800,"count":3}}}},
            "requests":[{{"id":7,"x_m":130,"y_m":90,"demand_kg":1.5,"service_s":120,"drone_eligible":true,"release_s":0,"earliest_s":10,"latest_s":900,"value":12.5}}{}]}}"#,
            extra_req
        )
    }

    #[test]
    fn generator_json_maps_every_field() {
        let l = parse_input(&sample("")).unwrap();
        let d = &l.data;
        assert_eq!(d.requests[0], vec![30.0, 40.0, 1.5, 1.0, 0.0, 10.0, 900.0, 12.5, 120.0]);
        assert_eq!((d.truck_vel, d.drone_vel, d.truck_cap, d.drone_cap, d.drone_lim), (8.33, 22.35, 200.0, 2.27, 1800.0));
        assert_eq!((d.truck_num, d.drone_num, d.close), (2, 3, Some(14400.0)));
        assert_eq!((d.truck_cost_coeff, d.drone_cost_coeff, d.truck_turnaround, d.drone_turnaround), (Some(0.001), Some(0.0004), Some(60.0), Some(30.0)));
        assert_eq!((d.decision_interval, d.max_wait), (Some(600.0), Some(3600.0)));
        assert_eq!(l.source_ids, Some(vec![7]));
    }

    #[test]
    fn duplicate_ids_and_bad_windows_are_rejected() {
        let dup = r#",{"id":7,"x_m":1,"y_m":1,"demand_kg":1,"service_s":0,"drone_eligible":false,"release_s":0,"earliest_s":0,"latest_s":10,"value":1}"#;
        assert!(parse_input(&sample(dup)).unwrap_err().contains("trùng id"));
        let bad = r#",{"id":8,"x_m":1,"y_m":1,"demand_kg":1,"service_s":0,"drone_eligible":false,"release_s":0,"earliest_s":50,"latest_s":10,"value":1}"#;
        assert!(parse_input(&sample(bad)).unwrap_err().contains("e = 50"));
        let missing = r#",{"id":9,"x_m":1,"y_m":1,"demand_kg":1,"drone_eligible":false,"release_s":0,"earliest_s":0,"latest_s":10,"value":1}"#;
        assert!(parse_input(&sample(missing)).unwrap_err().contains("service_s"));
    }

    #[test]
    fn legacy_rawinput_still_loads_with_defaults() {
        let l = parse_input(r#"{"requests":[[1,2,1,0,0,0,100]],"truck_vel":1,"drone_vel":1,"truck_cap":10,"drone_cap":1,"drone_lim":100,"truck_num":1,"drone_num":0,"close":1000}"#).unwrap();
        assert_eq!((l.data.decision_interval, l.data.max_wait), (None, None));
        assert_eq!(l.data.effective_max_wait(), crate::config::MAX_WAIT_TIME);
        assert!(l.source_ids.is_none());
    }
}
