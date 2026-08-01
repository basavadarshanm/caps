# solar_model.py
# This module handles the modeling of solar PV generation for the simulation engine.
# Two classes are provided:
#   SolarModel      – offline, clear-sky default profile (original)
#   SolarModelNASA  – fetches real hourly irradiance from NASA POWER API

import numpy as np
import os
import json
import requests


# ===========================================================================
# ORIGINAL SOLAR MODEL (clear-sky / offline)
# ===========================================================================
class SolarModel:
    """
    Solar PV Generation Model (clear-sky / offline)
    ------------------------------------------------
    Computes hourly solar energy generation (kWh) using a normalised
    irradiance profile.  The default profile is a typical clear-sky
    day for tropical / sub-tropical regions.

    Parameters
    ----------
    solar_capacity_kw  : float  – Installed PV capacity in kW
    efficiency         : float  – Overall system efficiency (default 18 %)
    irradiance_profile : array-like (length 24), optional
        Normalised hourly irradiance profile (0–1).
        Defaults to a clear-sky tropical profile.
    """

    def __init__(self, solar_capacity_kw, efficiency=0.18, irradiance_profile=None):
        self.solar_capacity_kw = solar_capacity_kw
        self.efficiency        = efficiency

        if irradiance_profile is None:
            self.irradiance_profile = np.array([
                0.00, 0.00, 0.00, 0.00, 0.05, 0.15,
                0.35, 0.55, 0.75, 0.90, 1.00, 0.95,
                0.85, 0.70, 0.55, 0.35, 0.20, 0.10,
                0.05, 0.00, 0.00, 0.00, 0.00, 0.00
            ])
        else:
            self.irradiance_profile = np.array(irradiance_profile)

    # ------------------------------------------------------------------
    def get_generation(self, hour: int) -> float:
        """Solar generation (kWh) at the given hour-of-day (0–23)."""
        h = hour % 24
        return self.solar_capacity_kw * self.irradiance_profile[h] * self.efficiency

    # ------------------------------------------------------------------
    def get_daily_energy(self) -> float:
        """Total daily solar energy (kWh)."""
        return sum(self.get_generation(h) for h in range(24))

    # ------------------------------------------------------------------
    def get_hourly_profile(self, num_hours: int = 24) -> np.ndarray:
        """Return an array of hourly generation values."""
        return np.array([self.get_generation(h) for h in range(num_hours)])


# ===========================================================================
# NASA POWER API SOLAR MODEL
# ===========================================================================
class SolarModelNASA:
    """
    Solar PV Generation Model backed by real irradiance data from NASA POWER.
    -------------------------------------------------------------------------
    Fetches ``ALLSKY_SFC_SW_DWN`` (W/m²) at hourly resolution for a given
    latitude / longitude and calendar year.

    Data is cached locally under ``outputs/solar_cache/`` to avoid repeated
    API calls.  Falls back to the clear-sky ``SolarModel`` if the network
    request fails.

    Parameters
    ----------
    solar_capacity_kw : float   – Installed PV capacity in kW
    latitude          : float   – Location latitude  (e.g. 12.97 for Bengaluru)
    longitude         : float   – Location longitude (e.g. 77.59)
    efficiency        : float   – PV system efficiency (default 18 %)
    year              : int     – Calendar year for historical irradiance (default 2022)
    """

    NASA_URL = "https://power.larc.nasa.gov/api/temporal/hourly/point"

    def __init__(
        self,
        solar_capacity_kw: float,
        latitude         : float,
        longitude        : float,
        efficiency       : float = 0.18,
        year             : int   = 2022,
    ):
        self.solar_capacity_kw = solar_capacity_kw
        self.latitude          = round(latitude,  4)
        self.longitude         = round(longitude, 4)
        self.efficiency        = efficiency
        self.year              = year

        # Cache directory
        root       = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
        self._cache_dir = os.path.join(root, "outputs", "solar_cache")
        os.makedirs(self._cache_dir, exist_ok=True)

        self._irradiance: np.ndarray | None = None  # W/m², length 8760+
        self._load_or_fetch()

    # ------------------------------------------------------------------
    @property
    def _cache_file(self) -> str:
        return os.path.join(
            self._cache_dir,
            f"nasa_{self.latitude}_{self.longitude}_{self.year}.json"
        )

    # ------------------------------------------------------------------
    def _load_or_fetch(self):
        if os.path.exists(self._cache_file):
            with open(self._cache_file) as fh:
                self._irradiance = np.array(json.load(fh), dtype=float)
        else:
            self._fetch_from_nasa()

    # ------------------------------------------------------------------
    def _fetch_from_nasa(self):
        """Call NASA POWER API and cache result."""
        params = {
            "parameters"    : "ALLSKY_SFC_SW_DWN",
            "community"     : "RE",
            "longitude"     : self.longitude,
            "latitude"      : self.latitude,
            "start"         : f"{self.year}0101",
            "end"           : f"{self.year}1231",
            "format"        : "JSON",
            "time-standard" : "LST",
            "header"        : "false",
        }
        try:
            resp = requests.get(self.NASA_URL, params=params, timeout=45)
            resp.raise_for_status()
            raw  = resp.json()
            data = raw["properties"]["parameter"]["ALLSKY_SFC_SW_DWN"]
            vals = [max(0.0, v) if v != -999 else 0.0 for v in data.values()]
            self._irradiance = np.array(vals, dtype=float)
            with open(self._cache_file, "w") as fh:
                json.dump(self._irradiance.tolist(), fh)
            print(f"✅ NASA POWER data fetched: {len(self._irradiance)} hours "
                  f"for ({self.latitude}, {self.longitude})")
        except Exception as exc:
            print(f"⚠️  NASA POWER fetch failed ({exc}). Using clear-sky fallback.")
            self._use_fallback()

    # ------------------------------------------------------------------
    def _use_fallback(self):
        """Synthetic clear-sky annual profile as a last resort."""
        base = SolarModel(solar_capacity_kw=1.0)
        # Normalised irradiance repeated over 8760 hours (W/m² equivalent)
        self._irradiance = np.array(
            [base.irradiance_profile[h % 24] * 1000.0 for h in range(8760)],
            dtype=float
        )

    # ------------------------------------------------------------------
    def get_generation(self, hour_of_year: int) -> float:
        """
        Solar generation (kWh) at the given hour of year (0–8759).

        Formula
        -------
        Generation (kWh) = Irradiance (W/m²) × panel_area (m²) × η / 1000
        where panel_area = solar_kw / (1.0 × η)  [at STC: 1000 W/m² → solar_kw kW]
        Simplifies to:  solar_kw × irradiance / 1000
        """
        h = int(hour_of_year) % len(self._irradiance)
        irr = self._irradiance[h]                 # W/m²
        generation = self.solar_capacity_kw * irr / 1000.0  # kWh
        return float(generation)

    # ------------------------------------------------------------------
    def get_profile(self, start_hour: int = 0, num_hours: int = 720) -> np.ndarray:
        """Return solar generation (kWh) for ``num_hours`` starting at ``start_hour``."""
        return np.array([
            self.get_generation(start_hour + h) for h in range(num_hours)
        ])

    # ------------------------------------------------------------------
    def get_annual_energy(self) -> float:
        """Total annual solar energy (kWh)."""
        return float(sum(self.get_generation(h)
                         for h in range(len(self._irradiance))))

    # ------------------------------------------------------------------
    def get_monthly_totals(self) -> list:
        """Approximate monthly solar energy (kWh) — splits 8760 h into 12 months."""
        days_in_month = [31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
        monthly = []
        hour = 0
        for days in days_in_month:
            n = days * 24
            total = sum(self.get_generation(hour + h) for h in range(n))
            monthly.append(round(total, 2))
            hour += n
        return monthly

    # ------------------------------------------------------------------
    @property
    def irradiance_data(self) -> np.ndarray:
        """Raw irradiance array (W/m²) for external use."""
        return self._irradiance


# ===========================================================================
# WEATHER-CONDITIONED IRRADIANCE HELPER
# ===========================================================================
WEATHER_EFFICIENCY_MAP = {
    "Sunny"         : 1.00,
    "Partly Cloudy" : 0.70,
    "Cloudy"        : 0.40,
    "Rainy"         : 0.20,
    "Night"         : 0.00,
}

def apply_weather_factor(base_generation: float, weather_condition: str) -> float:
    """
    Scale solar generation by a weather-condition factor.

    Parameters
    ----------
    base_generation   : float – Raw generation (kWh)
    weather_condition : str   – One of 'Sunny', 'Partly Cloudy', 'Cloudy', 'Rainy', 'Night'

    Returns
    -------
    float – Adjusted generation (kWh)
    """
    factor = WEATHER_EFFICIENCY_MAP.get(weather_condition, 0.7)
    return base_generation * factor


# ===========================================================================
# SELF-TEST
# ===========================================================================
if __name__ == "__main__":
    print("=== Clear-sky SolarModel (5 kW) ===")
    sm = SolarModel(solar_capacity_kw=5)
    daily = sm.get_daily_energy()
    print(f"Daily energy: {daily:.2f} kWh")
    print(f"Peak hour (11): {sm.get_generation(11):.3f} kWh")

    print("\n=== NASA POWER Model (5 kW, Bengaluru) ===")
    try:
        nasa = SolarModelNASA(5, latitude=12.97, longitude=77.59, year=2022)
        print(f"Annual energy : {nasa.get_annual_energy():.1f} kWh")
        print(f"Monthly totals: {nasa.get_monthly_totals()}")
    except Exception as e:
        print(f"Skipped (network): {e}")
