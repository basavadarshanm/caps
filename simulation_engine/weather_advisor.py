"""
weather_advisor.py
==================
2-day solar weather advisor using Open-Meteo API (free, no API key needed).

Features
--------
- Fetches real 48-hour forecast: cloud cover, rain probability, temperature,
  shortwave radiation (actual solar irradiance) for any Indian city
- Computes hourly solar generation estimate given a system size
- Generates human-readable daily advisories with alert flags
- Suggests optimal times to run heavy appliances
- Warns about charging strategy on bad-solar days

Open-Meteo API: https://api.open-meteo.com  (no registration required)
"""

import requests
import json
import os
from datetime import datetime, timedelta
from typing import Optional
import math


# ---------------------------------------------------------------------------
# Weather condition thresholds
# ---------------------------------------------------------------------------
CLOUD_SUNNY        = 20    # % cloud cover
CLOUD_PARTLY       = 50
CLOUD_CLOUDY       = 80
RAIN_WARN          = 40    # % precipitation probability — show warning
RAIN_HEAVY         = 70    # % — strong advisory

# Solar irradiance thresholds (W/m²)
IRRAD_GOOD         = 400
IRRAD_MODERATE     = 200
IRRAD_POOR         = 80

# Peak solar hours (IST)
SOLAR_START_HOUR   = 7
SOLAR_END_HOUR     = 18
PEAK_START         = 10
PEAK_END           = 15


class WeatherAdvisor:
    """
    Fetches 48-hour weather forecast and generates solar advisory messages.

    Parameters
    ----------
    latitude  : float – Location latitude  (default: Bengaluru 12.97)
    longitude : float – Location longitude (default: Bengaluru 77.59)
    solar_kw  : float – Installed solar capacity in kW (for generation estimate)
    """

    OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast"

    def __init__(self, latitude: float = 12.97, longitude: float = 77.59,
                 solar_kw: float = 3.0):
        self.lat      = round(latitude,  4)
        self.lon      = round(longitude, 4)
        self.solar_kw = float(solar_kw)
        self._raw     = None

        root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
        self._cache_dir  = os.path.join(root, "outputs", "weather_cache")
        os.makedirs(self._cache_dir, exist_ok=True)

    # ------------------------------------------------------------------
    @property
    def _cache_file(self) -> str:
        today = datetime.now().strftime("%Y%m%d")
        return os.path.join(self._cache_dir,
                            f"weather_{self.lat}_{self.lon}_{today}.json")

    # ------------------------------------------------------------------
    def fetch(self) -> dict:
        """Fetch and return full 48-hour forecast. Uses daily cache."""
        if os.path.exists(self._cache_file):
            with open(self._cache_file) as fh:
                self._raw = json.load(fh)
            return self._raw

        params = {
            "latitude"          : self.lat,
            "longitude"         : self.lon,
            "hourly"            : (
                "temperature_2m,"
                "precipitation_probability,"
                "cloud_cover,"
                "shortwave_radiation,"
                "weathercode"
            ),
            "timezone"          : "Asia/Kolkata",
            "forecast_days"     : 2,
        }
        try:
            resp = requests.get(self.OPEN_METEO_URL, params=params, timeout=15)
            resp.raise_for_status()
            self._raw = resp.json()
            with open(self._cache_file, "w") as fh:
                json.dump(self._raw, fh)
            return self._raw
        except Exception as exc:
            print(f"⚠️  Open-Meteo fetch failed ({exc}). Using synthetic fallback.")
            return self._synthetic_fallback()

    # ------------------------------------------------------------------
    def _synthetic_fallback(self) -> dict:
        """Generate a realistic synthetic 48-hour forecast when offline."""
        import random
        rng = random.Random(42)
        now = datetime.now().replace(minute=0, second=0, microsecond=0)

        times, temp, rain, cloud, rad, code = [], [], [], [], [], []
        for h in range(48):
            t = now + timedelta(hours=h)
            hr = t.hour
            is_day = SOLAR_START_HOUR <= hr <= SOLAR_END_HOUR

            # Daytime solar curve
            if is_day:
                angle = math.pi * (hr - SOLAR_START_HOUR) / (SOLAR_END_HOUR - SOLAR_START_HOUR)
                base_rad = 700 * math.sin(angle)
            else:
                base_rad = 0.0

            cl  = rng.randint(10, 60)
            rp  = rng.randint(0, 30)
            r   = base_rad * max(0, 1 - cl / 120)

            times.append(t.strftime("%Y-%m-%dT%H:%M"))
            temp.append(round(22 + 8 * math.sin(math.pi * hr / 12), 1))
            rain.append(rp)
            cloud.append(cl)
            rad.append(round(r, 1))
            code.append(1 if cl < 30 else (2 if cl < 60 else 3))

        self._raw = {
            "hourly": {
                "time"                      : times,
                "temperature_2m"            : temp,
                "precipitation_probability" : rain,
                "cloud_cover"               : cloud,
                "shortwave_radiation"       : rad,
                "weathercode"               : code,
            }
        }
        return self._raw

    # ------------------------------------------------------------------
    def get_2day_forecast(self) -> dict:
        """
        Process raw API data into a structured 2-day forecast.

        Returns
        -------
        dict with:
            today    : per-hour data + daily summary + advisory
            tomorrow : per-hour data + daily summary + advisory
            alerts   : list of warning messages
        """
        raw = self.fetch()
        h   = raw["hourly"]

        now   = datetime.now()
        today = now.date()
        tmrw  = today + timedelta(days=1)

        days = {str(today): [], str(tmrw): []}

        for i, t_str in enumerate(h["time"]):
            t = datetime.fromisoformat(t_str)
            d = str(t.date())
            if d not in days:
                continue

            irrad  = h["shortwave_radiation"][i]
            cloud  = h["cloud_cover"][i]
            rain   = h["precipitation_probability"][i]
            temp   = h["temperature_2m"][i]
            wcode  = h.get("weathercode", [0] * 48)[i]
            hr     = t.hour

            solar_gen = self._solar_estimate(irrad, hr)
            condition, icon = self._condition(cloud, rain, hr)

            days[d].append({
                "hour"          : hr,
                "time_str"      : t.strftime("%I:%M %p"),
                "condition"     : condition,
                "icon"          : icon,
                "cloud_pct"     : cloud,
                "rain_prob_pct" : rain,
                "temperature_c" : temp,
                "irradiance_wm2": round(irrad, 1),
                "solar_gen_kwh" : round(solar_gen, 3),
                "is_peak"       : PEAK_START <= hr <= PEAK_END,
                "is_daytime"    : SOLAR_START_HOUR <= hr <= SOLAR_END_HOUR,
            })

        today_data = self._summarise(days[str(today)], str(today))
        tmrw_data  = self._summarise(days[str(tmrw)], str(tmrw))
        alerts     = self._build_alerts(today_data, tmrw_data)

        return {
            "today"    : today_data,
            "tomorrow" : tmrw_data,
            "alerts"   : alerts,
            "location" : {"lat": self.lat, "lon": self.lon},
            "solar_kw" : self.solar_kw,
            "generated_at": now.isoformat(),
        }

    # ------------------------------------------------------------------
    def _solar_estimate(self, irrad_wm2: float, hour: int) -> float:
        """Estimate solar generation (kWh) from irradiance (W/m²)."""
        if not (SOLAR_START_HOUR <= hour <= SOLAR_END_HOUR):
            return 0.0
        efficiency = 0.18    # typical PV system
        return self.solar_kw * irrad_wm2 / 1000.0   # uses actual irrad

    # ------------------------------------------------------------------
    @staticmethod
    def _condition(cloud: float, rain: float, hour: int) -> tuple:
        if not (SOLAR_START_HOUR <= hour <= SOLAR_END_HOUR):
            return "Night", "🌙"
        if rain >= RAIN_HEAVY:
            return "Rainy", "🌧️"
        if rain >= RAIN_WARN:
            return "Light Rain", "🌦️"
        if cloud <= CLOUD_SUNNY:
            return "Sunny", "☀️"
        if cloud <= CLOUD_PARTLY:
            return "Partly Cloudy", "⛅"
        if cloud <= CLOUD_CLOUDY:
            return "Cloudy", "☁️"
        return "Very Cloudy", "🌫️"

    # ------------------------------------------------------------------
    def _summarise(self, hours: list, date_str: str) -> dict:
        if not hours:
            return {"date": date_str, "hourly": [], "daily_solar_kwh": 0}

        day_hours  = [h for h in hours if h["is_daytime"]]
        peak_hours = [h for h in hours if h["is_peak"]]

        daily_solar    = sum(h["solar_gen_kwh"] for h in hours)
        daily_irrad    = sum(h["irradiance_wm2"] for h in day_hours) / max(len(day_hours), 1)
        max_rain       = max((h["rain_prob_pct"] for h in day_hours), default=0)
        avg_cloud      = sum(h["cloud_pct"] for h in day_hours) / max(len(day_hours), 1)
        avg_temp       = sum(h["temperature_c"] for h in hours) / max(len(hours), 1)
        peak_solar     = sum(h["solar_gen_kwh"] for h in peak_hours)

        # Overall day condition
        if max_rain >= RAIN_HEAVY:
            overall, overall_icon = "Rainy Day", "🌧️"
            solar_score = "Poor"
        elif max_rain >= RAIN_WARN or avg_cloud > CLOUD_CLOUDY:
            overall, overall_icon = "Cloudy Day", "☁️"
            solar_score = "Below Average"
        elif avg_cloud > CLOUD_PARTLY:
            overall, overall_icon = "Partly Cloudy", "⛅"
            solar_score = "Moderate"
        else:
            overall, overall_icon = "Sunny Day", "☀️"
            solar_score = "Excellent"

        # Best 3 hours for appliances
        best_hours = sorted(day_hours, key=lambda x: x["solar_gen_kwh"], reverse=True)[:3]

        # Advisory
        advisory, advisory_type = self._daily_advisory(
            max_rain, avg_cloud, daily_solar, date_str)

        return {
            "date"             : date_str,
            "overall"          : overall,
            "overall_icon"     : overall_icon,
            "solar_score"      : solar_score,
            "daily_solar_kwh"  : round(daily_solar, 2),
            "peak_solar_kwh"   : round(peak_solar, 2),
            "avg_irradiance"   : round(daily_irrad, 1),
            "max_rain_prob"    : round(max_rain, 1),
            "avg_cloud_pct"    : round(avg_cloud, 1),
            "avg_temp_c"       : round(avg_temp, 1),
            "best_hours"       : [{"time": h["time_str"], "solar_kwh": h["solar_gen_kwh"]}
                                  for h in best_hours],
            "advisory"         : advisory,
            "advisory_type"    : advisory_type,  # info | warning | danger
            "hourly"           : hours,
        }

    # ------------------------------------------------------------------
    def _daily_advisory(self, rain: float, cloud: float, solar: float,
                         date_str: str) -> tuple:
        is_tomorrow = date_str != str(datetime.now().date())
        when        = "Tomorrow" if is_tomorrow else "Today"

        if rain >= RAIN_HEAVY:
            return (
                f"⚠️ **Heavy rain expected {when}** ({rain:.0f}% chance). "
                f"Solar output will be very low (~{solar:.1f} kWh). "
                f"{'Charge your battery from the grid tonight.' if is_tomorrow else 'Use stored battery power and grid as needed.'}",
                "danger"
            )
        if rain >= RAIN_WARN:
            return (
                f"🌦️ **Showers likely {when}** ({rain:.0f}% chance). "
                f"Expect reduced solar (~{solar:.1f} kWh, ~{100-int(cloud)}% of normal). "
                f"Keep battery above 50% charge.",
                "warning"
            )
        if cloud > CLOUD_CLOUDY:
            return (
                f"☁️ **Cloudy {when}** — solar output at ~{100-int(cloud/1.3):.0f}% capacity "
                f"({solar:.1f} kWh estimated). "
                f"Avoid running high-power appliances simultaneously.",
                "warning"
            )
        if cloud > CLOUD_PARTLY:
            return (
                f"⛅ **Partly cloudy {when}** — good solar between 10am–2pm "
                f"({solar:.1f} kWh estimated). "
                f"Schedule washing machine & water heater in peak hours.",
                "info"
            )
        return (
            f"☀️ **Excellent solar day {when}!** Estimated {solar:.1f} kWh generation. "
            f"Best hours: 10am–3pm. Run heavy appliances (AC, washing machine, "
            f"water heater) during peak solar to maximise savings.",
            "info"
        )

    # ------------------------------------------------------------------
    def _build_alerts(self, today: dict, tomorrow: dict) -> list:
        """Build a list of concise alert cards for the dashboard."""
        alerts = []

        # Rain alert
        for day_data in [today, tomorrow]:
            when = "Today" if day_data["date"] == str(datetime.now().date()) else "Tomorrow"
            if day_data["max_rain_prob"] >= RAIN_HEAVY:
                alerts.append({
                    "type"   : "danger",
                    "icon"   : "🌧️",
                    "title"  : f"Heavy Rain Alert — {when}",
                    "message": f"{day_data['max_rain_prob']:.0f}% chance of rain. "
                               f"Expected solar output: only {day_data['daily_solar_kwh']:.1f} kWh.",
                    "action" : "Charge battery from grid during off-peak hours (11pm–6am).",
                })
            elif day_data["max_rain_prob"] >= RAIN_WARN:
                alerts.append({
                    "type"   : "warning",
                    "icon"   : "🌦️",
                    "title"  : f"Rain Possible — {when}",
                    "message": f"{day_data['max_rain_prob']:.0f}% rain probability. "
                               f"Solar may be reduced to {day_data['daily_solar_kwh']:.1f} kWh.",
                    "action" : "Avoid scheduling power-intensive tasks in the afternoon.",
                })

        # Good solar day recommendation
        if today["solar_score"] == "Excellent":
            bh = today["best_hours"]
            times = ", ".join(h["time"] for h in bh[:2]) if bh else "10am–3pm"
            alerts.append({
                "type"   : "success",
                "icon"   : "☀️",
                "title"  : "Great Solar Day Today!",
                "message": f"Peak output expected around {times}. "
                           f"Total: ~{today['daily_solar_kwh']:.1f} kWh.",
                "action" : "Run washing machine, water heater & AC during peak hours.",
            })

        if tomorrow["solar_score"] == "Excellent":
            alerts.append({
                "type"   : "success",
                "icon"   : "🌅",
                "title"  : "Excellent Solar Forecast Tomorrow",
                "message": f"Expected ~{tomorrow['daily_solar_kwh']:.1f} kWh generation.",
                "action" : "Schedule energy-intensive tasks for tomorrow 10am–2pm.",
            })

        return alerts


# ===========================================================================
# CONVENIENCE FUNCTION (for use in backend)
# ===========================================================================
def get_2day_advisory(lat: float, lon: float, solar_kw: float = 3.0) -> dict:
    """One-call interface for the backend API."""
    advisor = WeatherAdvisor(lat, lon, solar_kw)
    return advisor.get_2day_forecast()


# ===========================================================================
# SELF-TEST
# ===========================================================================
if __name__ == "__main__":
    print("Fetching 2-day weather for Bengaluru…")
    result = get_2day_advisory(12.97, 77.59, solar_kw=3.0)

    print(f"\n📅 TODAY   — {result['today']['overall_icon']} {result['today']['overall']}")
    print(f"   Solar   : {result['today']['daily_solar_kwh']} kWh")
    print(f"   Advisory: {result['today']['advisory'][:80]}…")

    print(f"\n📅 TOMORROW — {result['tomorrow']['overall_icon']} {result['tomorrow']['overall']}")
    print(f"   Solar   : {result['tomorrow']['daily_solar_kwh']} kWh")
    print(f"   Advisory: {result['tomorrow']['advisory'][:80]}…")

    print(f"\n⚠️  ALERTS ({len(result['alerts'])} total):")
    for a in result["alerts"]:
        print(f"  [{a['type'].upper()}] {a['icon']} {a['title']}")
        print(f"    {a['action']}")
