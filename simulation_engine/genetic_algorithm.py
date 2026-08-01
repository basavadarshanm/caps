"""
genetic_algorithm.py
====================
Genetic Algorithm for optimal solar panel (kW) + battery (kWh) system sizing.

Pure-numpy implementation — no external GA library required.

Chromosome  : [solar_kw, battery_kwh]
Fitness     : Net Present Value (NPV, ₹)  — maximise
Constraint  : total system cost ≤ user budget  (violated → heavy penalty)
Selection   : Tournament (k = 3)
Crossover   : Blend crossover (BLX-α, α = 0.3)
Mutation    : Gaussian perturbation
Elitism     : Best individual always survives to next generation

Usage
-----
>>> from simulation_engine.genetic_algorithm import SystemSizingGA
>>> ga = SystemSizingGA(load_profile, solar_irradiance, monthly_kwh=300, budget_inr=200_000)
>>> result = ga.run()
>>> print(result["optimal_solar_kw"], result["optimal_battery_kwh"])
"""

import numpy as np
import os
import sys

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from simulation_engine.economics import (
    calculate_system_cost,
    calculate_monthly_bill,
    calculate_npv,
    calculate_payback,
    SYSTEM_LIFETIME_YEARS,
)


class SystemSizingGA:
    """
    Genetic Algorithm to find optimal solar (kW) and battery (kWh) sizes
    that maximise NPV subject to a budget constraint.

    Parameters
    ----------
    load_profile     : array-like – Hourly load in kWh
    solar_irradiance : array-like – Hourly irradiance in W/m² (same length as load)
    monthly_kwh      : float      – User's baseline monthly consumption
    budget_inr       : float      – Maximum allowed system cost (₹)
    population_size  : int        – Number of individuals per generation (default 30)
    generations      : int        – Number of GA generations (default 50)
    solar_range      : tuple      – (min, max) solar kW to search
    battery_range    : tuple      – (min, max) battery kWh to search
    crossover_prob   : float      – Probability of crossover (default 0.8)
    mutation_prob    : float      – Probability of mutating each gene (default 0.15)
    seed             : int        – Random seed (default 42)
    """

    def __init__(
        self,
        load_profile    ,
        solar_irradiance,
        monthly_kwh     : float,
        budget_inr      : float,
        population_size : int   = 30,
        generations     : int   = 50,
        solar_range     : tuple = (0.5, 20.0),
        battery_range   : tuple = (0.0, 50.0),
        crossover_prob  : float = 0.80,
        mutation_prob   : float = 0.15,
        seed            : int   = 42,
    ):
        self.load       = np.array(load_profile,     dtype=float)
        self.irrad      = np.array(solar_irradiance, dtype=float)
        self.monthly_kwh = float(monthly_kwh)
        self.budget     = float(budget_inr)
        self.pop_size   = population_size
        self.gens       = generations
        self.sol_range  = solar_range
        self.bat_range  = battery_range
        self.cx_prob    = crossover_prob
        self.mut_prob   = mutation_prob
        self.rng        = np.random.default_rng(seed)

        self.best_ind     = None
        self.best_fitness = -np.inf
        self.history      = []          # per-generation stats

    # ---------------------------------------------------------------
    # SIMULATION ORACLE
    # ---------------------------------------------------------------
    def _simulate(self, solar_kw: float, battery_kwh: float):
        """
        Fast hour-by-hour energy balance simulation.

        Returns
        -------
        (total_solar_used_kwh, total_grid_kwh)
        """
        T           = len(self.load)
        solar_gen   = self.irrad[:T] / 1000.0 * solar_kw  # W/m² → kWh

        soc         = battery_kwh * 0.50
        soc_min     = battery_kwh * 0.20
        soc_max     = battery_kwh
        max_rate    = max(battery_kwh * 0.50, 0.1)
        ch_eff      = 0.95
        dc_eff      = 0.95

        total_solar_used = 0.0
        total_grid       = 0.0

        for h in range(T):
            load   = self.load[h]
            solar  = solar_gen[h]

            # Solar → Load
            s2l    = min(solar, load)
            rem    = load - s2l
            excess = solar - s2l
            total_solar_used += s2l

            # Excess solar → Battery
            if excess > 0 and soc < soc_max:
                can_charge = min(max_rate, (soc_max - soc) / ch_eff)
                soc       += min(excess, can_charge) * ch_eff

            # Battery → remaining load
            if rem > 0 and soc > soc_min:
                can_dc  = min(max_rate, (soc - soc_min) / dc_eff)
                dc      = min(rem / dc_eff, can_dc)
                dc      = max(dc, 0)
                soc    -= dc
                del_    = dc * dc_eff
                rem    -= del_
                total_solar_used += del_

            total_grid += max(rem, 0)
            soc = np.clip(soc, 0, soc_max)

        return total_solar_used, total_grid

    # ---------------------------------------------------------------
    # FITNESS FUNCTION
    # ---------------------------------------------------------------
    def _fitness(self, individual: np.ndarray) -> float:
        solar_kw, battery_kwh = individual

        sys_cost = calculate_system_cost(solar_kw, battery_kwh)
        cost     = sys_cost["total_system_cost"]
        maint    = sys_cost["annual_maintenance"]

        # Budget penalty: heavy quadratic penalty for exceeding budget
        if cost > self.budget:
            excess = (cost - self.budget) / self.budget
            return -1e6 * (1 + excess ** 2)

        _, grid_kwh = self._simulate(solar_kw, battery_kwh)

        T      = len(self.load)
        scale  = 8760.0 / T                        # annualise

        annual_grid     = grid_kwh   * scale
        annual_baseline = self.monthly_kwh * 12

        baseline_bill   = calculate_monthly_bill(self.monthly_kwh)["total_bill"] * 12
        solar_bill      = calculate_monthly_bill(annual_grid / 12)["total_bill"] * 12
        annual_savings  = baseline_bill - solar_bill

        npv_data = calculate_npv(annual_savings, cost, maint)
        return npv_data["npv"]

    # ---------------------------------------------------------------
    # GA OPERATORS
    # ---------------------------------------------------------------
    def _init_population(self) -> np.ndarray:
        pop = np.zeros((self.pop_size, 2))
        pop[:, 0] = self.rng.uniform(*self.sol_range, size=self.pop_size)
        pop[:, 1] = self.rng.uniform(*self.bat_range, size=self.pop_size)
        return pop

    def _tournament_select(self, pop: np.ndarray, fits: np.ndarray, n: int) -> np.ndarray:
        selected = []
        for _ in range(n):
            idx    = self.rng.choice(len(pop), size=3, replace=False)
            winner = idx[np.argmax(fits[idx])]
            selected.append(pop[winner].copy())
        return np.array(selected)

    def _blend_crossover(self, p1: np.ndarray, p2: np.ndarray) -> tuple:
        if self.rng.random() > self.cx_prob:
            return p1.copy(), p2.copy()
        alpha  = 0.30
        c1, c2 = np.zeros(2), np.zeros(2)
        for i in range(2):
            lo  = min(p1[i], p2[i])
            hi  = max(p1[i], p2[i])
            sp  = hi - lo
            c1[i] = self.rng.uniform(lo - alpha * sp, hi + alpha * sp)
            c2[i] = self.rng.uniform(lo - alpha * sp, hi + alpha * sp)
        return c1, c2

    def _mutate(self, ind: np.ndarray) -> np.ndarray:
        m = ind.copy()
        if self.rng.random() < self.mut_prob:
            m[0] += self.rng.normal(0, 1.0)          # solar ± 1 kW
        if self.rng.random() < self.mut_prob:
            m[1] += self.rng.normal(0, 2.0)          # battery ± 2 kWh
        m[0] = np.clip(m[0], *self.sol_range)
        m[1] = np.clip(m[1], *self.bat_range)
        return m

    # ---------------------------------------------------------------
    # MAIN RUN METHOD
    # ---------------------------------------------------------------
    def run(self, progress_callback=None) -> dict:
        """
        Execute the Genetic Algorithm.

        Parameters
        ----------
        progress_callback : callable, optional
            Called each generation as
            ``callback(generation, best_fitness, best_individual)``.

        Returns
        -------
        dict
            Full result including optimal configuration, economics, and GA history.
        """
        pop = self._init_population()

        for gen in range(self.gens):
            fits      = np.array([self._fitness(ind) for ind in pop])
            best_idx  = int(np.argmax(fits))
            gen_best  = float(fits[best_idx])

            if gen_best > self.best_fitness:
                self.best_fitness = gen_best
                self.best_ind     = pop[best_idx].copy()

            valid_fits = fits[fits > -1e5]
            self.history.append({
                "generation"    : gen,
                "best_fitness"  : round(gen_best, 2),
                "avg_fitness"   : round(float(valid_fits.mean()), 2) if len(valid_fits) else 0,
                "best_solar_kw" : round(float(pop[best_idx][0]), 3),
                "best_batt_kwh" : round(float(pop[best_idx][1]), 3),
            })

            if progress_callback:
                progress_callback(gen, gen_best, pop[best_idx])

            # Selection → Crossover → Mutation
            selected = self._tournament_select(pop, fits, self.pop_size)
            new_pop  = []
            for i in range(0, self.pop_size, 2):
                p1 = selected[i]
                p2 = selected[min(i + 1, self.pop_size - 1)]
                c1, c2 = self._blend_crossover(p1, p2)
                new_pop.extend([self._mutate(c1), self._mutate(c2)])

            # Elitism: always keep current best
            new_pop[0] = self.best_ind.copy()
            pop        = np.array(new_pop[: self.pop_size])

        return self._package_result()

    # ---------------------------------------------------------------
    # RESULT PACKAGING
    # ---------------------------------------------------------------
    def _package_result(self) -> dict:
        if self.best_ind is None:
            return {"error": "GA did not converge — no feasible solution found."}

        solar_kw    = round(float(self.best_ind[0]), 2)
        battery_kwh = round(float(self.best_ind[1]), 2)

        solar_used, grid_kwh = self._simulate(solar_kw, battery_kwh)
        T     = len(self.load)
        scale = 8760.0 / T

        annual_grid       = grid_kwh  * scale
        annual_solar_used = solar_used * scale
        annual_baseline   = self.monthly_kwh * 12

        sys_cost = calculate_system_cost(solar_kw, battery_kwh)
        cost     = sys_cost["total_system_cost"]
        maint    = sys_cost["annual_maintenance"]

        baseline_bill  = calculate_monthly_bill(self.monthly_kwh)["total_bill"] * 12
        solar_bill     = calculate_monthly_bill(annual_grid / 12)["total_bill"] * 12
        annual_savings = baseline_bill - solar_bill

        npv_data       = calculate_npv(annual_savings, cost, maint)
        payback        = calculate_payback(cost, annual_savings, maint)
        self_suf       = min(100.0, annual_solar_used / annual_baseline * 100)
        grid_red       = min(100.0, (1 - annual_grid / annual_baseline) * 100)

        return {
            "optimal_solar_kw"    : solar_kw,
            "optimal_battery_kwh" : battery_kwh,
            "system_cost_inr"     : round(cost, 2),
            "annual_savings_inr"  : round(annual_savings, 2),
            "monthly_savings_inr" : round(annual_savings / 12, 2),
            "npv_inr"             : npv_data["npv"],
            "payback_years"       : payback if payback != float("inf") else None,
            "self_sufficiency_pct": round(self_suf, 1),
            "grid_reduction_pct"  : round(grid_red, 1),
            "annual_solar_kwh"    : round(annual_solar_used, 1),
            "annual_grid_kwh"     : round(annual_grid, 1),
            "system_breakdown"    : sys_cost,
            "npv_cash_flow"       : npv_data["cumulative_cash_flow"],
            "ga_history"          : self.history,
            "ga_generations"      : self.gens,
            "budget_inr"          : self.budget,
            "within_budget"       : cost <= self.budget,
        }


# ===========================================================================
# SELF-TEST
# ===========================================================================
if __name__ == "__main__":
    import sys, os
    sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

    # Synthetic test data
    np.random.seed(0)
    T     = 168          # 1 week
    load  = np.random.uniform(0.3, 2.5, T)

    # Simple clear-sky irradiance (W/m²)
    from simulation_engine.solar_model import SolarModel
    sm    = SolarModel(solar_capacity_kw=1.0)
    irrad = np.array([sm.irradiance_profile[h % 24] * 1000 for h in range(T)])

    print("Running GA (10 generations, small test)…")
    ga = SystemSizingGA(
        load_profile    = load,
        solar_irradiance= irrad,
        monthly_kwh     = 300,
        budget_inr      = 3_00_000,
        population_size = 10,
        generations     = 10,
        seed            = 42,
    )
    res = ga.run()

    print(f"Optimal solar  : {res['optimal_solar_kw']} kW")
    print(f"Optimal battery: {res['optimal_battery_kwh']} kWh")
    print(f"System cost    : ₹{res['system_cost_inr']:,.0f}")
    print(f"Annual savings : ₹{res['annual_savings_inr']:,.0f}")
    print(f"NPV            : ₹{res['npv_inr']:,.0f}")
    print(f"Payback        : {res['payback_years']} years")
    print(f"Self-suf       : {res['self_sufficiency_pct']} %")
