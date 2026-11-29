//! Time zone and story-day helpers. Storage is UTC; `story_date` is the local
//! day under the configured day start (default 04:00), so 02:00 on the 28th
//! belongs to the story day of the 27th.

use chrono::{DateTime, Duration, FixedOffset, Local, NaiveDate, NaiveDateTime, NaiveTime, TimeZone, Utc};

/// `timezone` config: "system" (OS local time), "UTC", or a fixed offset "+07:00".
#[derive(Debug, Clone, Copy, PartialEq)]
pub enum Tz {
    System,
    Fixed(FixedOffset),
}

impl Tz {
    pub fn parse(s: &str) -> Result<Tz, String> {
        let t = s.trim();
        if t.eq_ignore_ascii_case("system") || t.is_empty() {
            return Ok(Tz::System);
        }
        if t.eq_ignore_ascii_case("utc") || t.eq_ignore_ascii_case("z") {
            return Ok(Tz::Fixed(FixedOffset::east_opt(0).unwrap()));
        }
        let (sign, rest) = match t.as_bytes()[0] {
            b'+' => (1, &t[1..]),
            b'-' => (-1, &t[1..]),
            _ => return Err(format!("timezone must be \"system\", \"UTC\" or \"+HH:MM\", got {s:?}")),
        };
        let mins = parse_hhmm(rest).ok_or_else(|| format!("bad timezone offset {s:?}"))?;
        if mins > 14 * 60 {
            return Err(format!("timezone offset out of range: {s:?}"));
        }
        Ok(Tz::Fixed(FixedOffset::east_opt(sign * mins as i32 * 60).unwrap()))
    }

    pub fn to_local(&self, t: DateTime<Utc>) -> NaiveDateTime {
        match self {
            Tz::System => t.with_timezone(&Local).naive_local(),
            Tz::Fixed(o) => t.with_timezone(o).naive_local(),
        }
    }

    /// Local wall time to UTC. Ambiguous times take the earliest instant; times
    /// skipped by a DST jump move forward one hour.
    pub fn from_local(&self, n: NaiveDateTime) -> DateTime<Utc> {
        match self {
            Tz::System => Local
                .from_local_datetime(&n)
                .earliest()
                .or_else(|| Local.from_local_datetime(&(n + Duration::hours(1))).earliest())
                .map(|d| d.with_timezone(&Utc))
                .unwrap_or_else(|| Utc.from_utc_datetime(&n)),
            Tz::Fixed(o) => o.from_local_datetime(&n).unwrap().with_timezone(&Utc),
        }
    }
}

fn parse_hhmm(s: &str) -> Option<u32> {
    let (h, m) = s.split_once(':')?;
    if h.len() != 2 || m.len() != 2 {
        return None;
    }
    let h: u32 = h.parse().ok()?;
    let m: u32 = m.parse().ok()?;
    (h < 24 && m < 60).then_some(h * 60 + m)
}

/// `day_start` config ("HH:MM").
#[derive(Debug, Clone, Copy, PartialEq)]
pub struct DayStart(u32);

impl DayStart {
    pub fn parse(s: &str) -> Result<DayStart, String> {
        parse_hhmm(s.trim())
            .map(DayStart)
            .ok_or_else(|| format!("day_start must be \"HH:MM\", got {s:?}"))
    }
    pub fn minutes(&self) -> u32 {
        self.0
    }
    fn time(&self) -> NaiveTime {
        NaiveTime::from_hms_opt(self.0 / 60, self.0 % 60, 0).unwrap()
    }
}

pub fn story_date(tz: Tz, ds: DayStart, t: DateTime<Utc>) -> NaiveDate {
    (tz.to_local(t) - Duration::minutes(ds.0 as i64)).date()
}

/// UTC [start, end) of story day `d`.
pub fn day_bounds(tz: Tz, ds: DayStart, d: NaiveDate) -> (DateTime<Utc>, DateTime<Utc>) {
    let start = tz.from_local(d.and_time(ds.time()));
    let end = tz.from_local(d.succ_opt().unwrap().and_time(ds.time()));
    (start, end)
}

/// First story-day boundary strictly after `t`.
pub fn next_boundary(tz: Tz, ds: DayStart, t: DateTime<Utc>) -> DateTime<Utc> {
    day_bounds(tz, ds, story_date(tz, ds, t)).1
}

pub fn fmt_utc(t: DateTime<Utc>) -> String {
    t.format("%Y-%m-%dT%H:%M:%SZ").to_string()
}

#[cfg(test)]
mod tests {
    use super::*;

    fn utc(s: &str) -> DateTime<Utc> {
        DateTime::parse_from_rfc3339(s).unwrap().with_timezone(&Utc)
    }
    fn jkt() -> Tz {
        Tz::parse("+07:00").unwrap()
    }
    fn four() -> DayStart {
        DayStart::parse("04:00").unwrap()
    }

    #[test]
    fn parses_tz() {
        assert_eq!(Tz::parse("system").unwrap(), Tz::System);
        assert_eq!(Tz::parse("UTC").unwrap(), Tz::Fixed(FixedOffset::east_opt(0).unwrap()));
        assert_eq!(
            Tz::parse("-05:30").unwrap(),
            Tz::Fixed(FixedOffset::east_opt(-(5 * 3600 + 1800)).unwrap())
        );
        assert!(Tz::parse("Asia/Jakarta").is_err());
    }

    #[test]
    fn late_night_belongs_to_previous_day() {
        // 02:00 Jakarta on the 28th = 19:00 UTC on the 27th
        assert_eq!(
            story_date(jkt(), four(), utc("2026-11-27T19:00:00Z")),
            NaiveDate::from_ymd_opt(2026, 11, 27).unwrap()
        );
        // 03:59:59 local on the 28th still the 27th
        assert_eq!(
            story_date(jkt(), four(), utc("2026-11-27T20:59:59Z")),
            NaiveDate::from_ymd_opt(2026, 11, 27).unwrap()
        );
        // 04:00 local on the 28th is the 28th
        assert_eq!(
            story_date(jkt(), four(), utc("2026-11-27T21:00:00Z")),
            NaiveDate::from_ymd_opt(2026, 11, 28).unwrap()
        );
    }

    #[test]
    fn bounds_and_next_boundary() {
        let d = NaiveDate::from_ymd_opt(2026, 11, 27).unwrap();
        let (s, e) = day_bounds(jkt(), four(), d);
        assert_eq!(s, utc("2026-11-26T21:00:00Z"));
        assert_eq!(e, utc("2026-11-27T21:00:00Z"));
        assert_eq!(next_boundary(jkt(), four(), utc("2026-11-27T12:00:00Z")), e);
        assert_eq!(next_boundary(jkt(), four(), e), utc("2026-11-28T21:00:00Z"));
    }

    #[test]
    fn formats_utc() {
        assert_eq!(fmt_utc(utc("2026-11-27T01:02:03.900Z")), "2026-11-27T01:02:03Z");
    }
}
