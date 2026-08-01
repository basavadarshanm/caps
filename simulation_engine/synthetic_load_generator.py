"""
synthetic_load_generator.py
============================
Generates realistic hourly load profiles from a user's monthly kWh input.

Pipeline:
  1. Load pre-trained K-Means cluster centroids (from smart meter data)
  2. Load Markov transition matrix (day-to-day cluster transitions)
  3. Walk the Markov chain to select a daily cluster sequence
  4. Use cluster centroids to build an hourly load profile
  5. Apply energy scaling so total matches the user's monthly kWh
  6. Apply hourly mean correction to preserve natural intra-day shape

Usage
-----
>>> from simulation_engine.synthetic_load_generator import SyntheticLoadGenerator
>>> gen = SyntheticLoadGenerator()
>>> hourly_load = gen.generate(monthly_kwh=300.0, num_days=30)
>>> # hourly_load.shape == (720,)
"""

import numpy as np
import os
import joblib


class SyntheticLoadGenerator:
    """
    Generates realistic hourly load profiles using K-Means + Markov chain.

    The generator uses cluster centroids learned from real smart-meter data
    and a Markov transition matrix to produce day sequences that mimic
    natural day-to-day consumption behaviour.

    Parameters
    ----------
    kmeans_path : str, optional
        Path to the pre-trained KMeans model (.pkl). Defaults to the
        file in the ``synthetic_load/`` directory.
    markov_path : str, optional
        Path to the Markov transition matrix (.npy).
    """

    def __init__(self, kmeans_path: str = None, markov_path: str = None):
        ROOT   = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
        SYNTH  = os.path.join(ROOT, "synthetic_load")

        if kmeans_path is None:
            kmeans_path = os.path.join(SYNTH, "kmeans_model.pkl")
        if markov_path is None:
            markov_path = os.path.join(SYNTH, "markov_transition.npy")

        self.kmeans     = joblib.load(kmeans_path)
        self.transition = np.load(markov_path)
        self.K          = self.kmeans.n_clusters
        self.centroids  = self.kmeans.cluster_centers_   # (K, 24)
        self.states     = 24 * self.K

    # ------------------------------------------------------------------
    def generate(
        self,
        monthly_kwh : float,
        num_days    : int  = 30,
        seed        : int  = None,
    ) -> np.ndarray:
        """
        Generate a synthetic hourly load profile.

        Parameters
        ----------
        monthly_kwh : float
            Target monthly energy consumption (kWh).
        num_days : int
            Number of days to generate (default 30 → 720 hours).
        seed : int, optional
            Random seed for reproducibility.

        Returns
        -------
        np.ndarray
            Hourly load values, shape ``(num_days * 24,)``.
        """
        if seed is not None:
            np.random.seed(seed)

        total_hours = num_days * 24

        # ---- Walk the Markov chain to build raw hourly profile -----------
        synthetic = []
        cluster   = np.random.randint(self.K)
        state     = cluster   # initial state (hour 0, random cluster)

        for t in range(total_hours):
            hour    = t % 24
            cluster = state % self.K

            # Centroid value + tiny Gaussian noise (±1 %) for realism
            base  = self.centroids[cluster][hour]
            noise = np.random.normal(0, base * 0.01) if base > 0 else 0.0
            synthetic.append(max(0.0, base + noise))

            # Markov transition to next state
            row = self.transition[state]
            state = (np.random.choice(self.states, p=row)
                     if row.sum() > 0
                     else np.random.randint(self.states))

        synthetic = np.array(synthetic, dtype=float)

        # ---- Global energy scaling to match monthly_kwh ------------------
        raw_total = synthetic.sum()
        if raw_total > 0:
            synthetic *= monthly_kwh / raw_total

        # ---- Hourly mean correction (preserves within-day shape) ---------
        synthetic = self._hourly_correction(synthetic)

        # ---- Final re-scale to guarantee exact total ---------------------
        total = synthetic.sum()
        if total > 0:
            synthetic *= monthly_kwh / total

        return synthetic

    # ------------------------------------------------------------------
    def _hourly_correction(self, synthetic: np.ndarray) -> np.ndarray:
        """
        Scale each hour-of-day bucket independently so the within-day
        load shape matches the average of all K cluster centroids.

        This prevents the Markov walk from producing a flat profile that
        only satisfies the total energy constraint but loses the morning
        peak / evening peak structure.
        """
        centroid_hourly_mean = self.centroids.mean(axis=0)   # (24,)

        n_days            = len(synthetic) // 24
        reshaped          = synthetic[: n_days * 24].reshape(n_days, 24)
        synthetic_h_mean  = reshaped.mean(axis=0)             # (24,)

        corrected = synthetic.copy()
        for h in range(24):
            if synthetic_h_mean[h] > 0:
                corrected[h::24] *= centroid_hourly_mean[h] / synthetic_h_mean[h]

        return corrected

    # ------------------------------------------------------------------
    def get_daily_profiles(
        self,
        monthly_kwh : float,
        num_days    : int  = 30,
        seed        : int  = None,
    ) -> np.ndarray:
        """
        Convenience method returning load shaped as ``(num_days, 24)``.
        """
        hourly = self.generate(monthly_kwh, num_days, seed)
        return hourly.reshape(num_days, 24)

    # ------------------------------------------------------------------
    def get_stats(self, profile: np.ndarray) -> dict:
        """Return basic statistics about a generated profile."""
        return {
            "total_kwh"    : round(float(profile.sum()), 3),
            "daily_avg_kwh": round(float(profile.sum() / (len(profile) / 24)), 3),
            "peak_kw"      : round(float(profile.max()), 3),
            "min_kw"       : round(float(profile.min()), 3),
            "mean_kw"      : round(float(profile.mean()), 3),
            "hours"        : len(profile),
        }


# ===========================================================================
# SELF-TEST
# ===========================================================================
if __name__ == "__main__":
    gen     = SyntheticLoadGenerator()
    profile = gen.generate(monthly_kwh=300.0, num_days=30, seed=42)
    stats   = gen.get_stats(profile)

    print(f"Generated profile  : {len(profile)} hours")
    print(f"Total energy       : {stats['total_kwh']} kWh  (target: 300.0)")
    print(f"Daily avg          : {stats['daily_avg_kwh']} kWh/day")
    print(f"Peak               : {stats['peak_kw']} kW")
    print(f"First 24 h values  : {profile[:24].round(4)}")
