"""
economics.py  (Real-World Indian Market Edition)
=================================================
Updated with realistic 2024-25 Indian solar market pricing.

Key changes from previous version
----------------------------------
• Solar installed cost: ₹40,000/kW  (was ₹50,000)
• Battery (LFP):        ₹12,000/kWh (was ₹15,000)
• Installation fixed:   ₹15,000     (was ₹20,000)
• Minimum viable budget: ₹55,000 (1 kW on-grid, no battery)
• 5 pre-defined budget packages for user guidance

Budget Packages (2024 Indian market)
-------------------------------------
Starter  : ₹50k–80k  →  1 kW solar, no battery
Basic    : ₹80k–1.5L →  2 kW solar, no battery OR 1 kW + 2.4 kWh
Standard : ₹1.5L–3L  →  3 kW solar + 5 kWh battery
Premium  : ₹3L–5L    →  5 kW solar + 10 kWh battery
Pro      : ₹5L+      →  8 kW solar + 15 kWh battery

BESCOM Karnataka Domestic Tariff Slabs (LT-2A, 2024-25)
"""

# ---------------------------------------------------------------------------
# BESCOM Karnataka Domestic Tariff Slabs (LT-2A, 2024-25)
# ---------------------------------------------------------------------------
BESCOM_SLABS = [
    (30,           3.15),
    (100,          6.00),
    (200,          7.30),
    (float('inf'), 8.50),
]
FIXED_CHARGE_PER_MONTH   = 50.0
FUEL_ADJUSTMENT_PER_UNIT = 0.10

# ---------------------------------------------------------------------------
# Real-World Indian Market Costs (2024-25)
# ---------------------------------------------------------------------------
SOLAR_COST_PER_KW        = 40_000   # ₹/kW (panels + inverter, installed)
BATTERY_COST_PER_KWH     = 12_000   # ₹/kWh (LFP lithium iron phosphate)
INSTALLATION_FIXED       = 15_000   # ₹ (wiring, mounting, commissioning)
MAINTENANCE_RATE         = 0.01     # 1% of system cost per year

MINIMUM_BUDGET           = 55_000   # ₹ — smallest viable system (1 kW on-grid)

# ---------------------------------------------------------------------------
# Financial Parameters
# ---------------------------------------------------------------------------
DISCOUNT_RATE            = 0.08
SYSTEM_LIFETIME_YEARS    = 25
ELECTRICITY_INFLATION    = 0.05     # 5% annual tariff escalation

# ---------------------------------------------------------------------------
# Pre-Defined Budget Packages
# ---------------------------------------------------------------------------
BUDGET_PACKAGES = [
    {
        "id"           : "starter",
        "name"         : "Starter",
        "emoji"        : "🌱",
        "budget_min"   : 50_000,
        "budget_max"   : 80_000,
        "solar_kw"     : 1.0,
        "battery_kwh"  : 0.0,
        "type"         : "On-Grid (Net Metering)",
        "best_for"     : "Flats & small homes < 150 kWh/month",
        "highlights"   : [
            "Exports surplus to grid (net metering)",
            "No battery — grid backup always on",
            "Lowest upfront cost",
            "BESCOM subsidy eligible",
        ],
        "subsidy_inr"  : 14_588,    # PM Surya Ghar for 1 kW (2024)
    },
    {
        "id"           : "basic",
        "name"         : "Basic",
        "emoji"        : "⚡",
        "budget_min"   : 80_000,
        "budget_max"   : 1_50_000,
        "solar_kw"     : 2.0,
        "battery_kwh"  : 0.0,
        "type"         : "On-Grid (Net Metering)",
        "best_for"     : "Homes using 150–250 kWh/month",
        "highlights"   : [
            "2× more solar than Starter",
            "Covers most daytime load",
            "Net metering credits for surplus",
            "BESCOM subsidy eligible",
        ],
        "subsidy_inr"  : 18_000,    # PM Surya Ghar for 2 kW (2024)
    },
    {
        "id"           : "standard",
        "name"         : "Standard",
        "emoji"        : "🔋",
        "budget_min"   : 1_50_000,
        "budget_max"   : 3_00_000,
        "solar_kw"     : 3.0,
        "battery_kwh"  : 5.0,
        "type"         : "Hybrid (Grid + Solar + Battery)",
        "best_for"     : "Homes using 200–350 kWh/month",
        "highlights"   : [
            "5 kWh battery — ~4–6 hrs backup",
            "Use solar at night via battery",
            "70–80% grid independence",
            "Best value for most Indian homes",
        ],
        "subsidy_inr"  : 0,
    },
    {
        "id"           : "premium",
        "name"         : "Premium",
        "emoji"        : "🚀",
        "budget_min"   : 3_00_000,
        "budget_max"   : 5_00_000,
        "solar_kw"     : 5.0,
        "battery_kwh"  : 10.0,
        "type"         : "Hybrid (Grid + Solar + Battery)",
        "best_for"     : "Homes using 300–500 kWh/month",
        "highlights"   : [
            "10 kWh battery — full-night backup",
            "85–95% grid independence",
            "EV charging ready",
            "Handles peak summer load",
        ],
        "subsidy_inr"  : 0,
    },
    {
        "id"           : "pro",
        "name"         : "Pro",
        "emoji"        : "🏆",
        "budget_min"   : 5_00_000,
        "budget_max"   : 15_00_000,
        "solar_kw"     : 8.0,
        "battery_kwh"  : 15.0,
        "type"         : "Off-Grid Capable",
        "best_for"     : "Large homes & small businesses > 500 kWh/month",
        "highlights"   : [
            "Near-zero electricity bills",
            "15 kWh battery — 1–2 day autonomy",
            "Sell excess to DISCOM",
            "Full power during grid outages",
        ],
        "subsidy_inr"  : 0,
    },
]


def get_package_for_budget(budget_inr: float) -> dict:
    """
    Return the best-fit package for a given budget.
    Also returns the actual cost, after-subsidy cost, and what you get.
    """
    if budget_inr < MINIMUM_BUDGET:
        return {
            "feasible"    : False,
            "message"     : f"Minimum viable solar system requires ₹{MINIMUM_BUDGET:,.0f}. "
                            f"Consider PM Surya Ghar subsidy to reduce upfront cost.",
            "minimum_budget": MINIMUM_BUDGET,
        }

    # Find best package within budget (pick the largest that fits)
    chosen = BUDGET_PACKAGES[0]   # fallback to Starter
    for pkg in BUDGET_PACKAGES:
        cost = calculate_system_cost(pkg["solar_kw"], pkg["battery_kwh"])
        net_cost = cost["total_system_cost"] - pkg["subsidy_inr"]
        if net_cost <= budget_inr:
            chosen = pkg

    cost_data  = calculate_system_cost(chosen["solar_kw"], chosen["battery_kwh"])
    net_cost   = cost_data["total_system_cost"] - chosen["subsidy_inr"]
    budget_rem = budget_inr - net_cost

    return {
        "feasible"         : True,
        "package"          : chosen,
        "cost_before_subsidy": cost_data["total_system_cost"],
        "subsidy_inr"      : chosen["subsidy_inr"],
        "cost_after_subsidy": round(net_cost, 0),
        "budget_remaining" : round(max(budget_rem, 0), 0),
        "system_breakdown" : cost_data,
        "note"             : _package_note(chosen, budget_rem),
    }


def _package_note(pkg: dict, remaining: float) -> str:
    if remaining > 60_000:
        return (f"Your budget has ₹{remaining:,.0f} headroom. "
                f"Consider upgrading to add battery storage for night use.")
    if pkg["battery_kwh"] == 0:
        return ("No battery in this plan — you'll rely on grid at night. "
                "Adding even a 2.4 kWh battery costs ~₹29k and gives 2–3 hrs backup.")
    return f"Great fit! This covers {pkg['best_for']}."


# ===========================================================================
# MONTHLY BILL CALCULATOR
# ===========================================================================
def calculate_monthly_bill(monthly_kwh: float) -> dict:
    remaining      = float(monthly_kwh)
    energy_charge  = 0.0
    slab_breakdown = []
    prev_limit     = 0

    for limit, rate in BESCOM_SLABS:
        if remaining <= 0:
            break
        slab_units = (remaining if limit == float('inf')
                      else min(remaining, limit - prev_limit))
        charge = slab_units * rate
        energy_charge += charge

        if slab_units > 0:
            slab_label = (f"{int(prev_limit)+1}–∞" if limit == float('inf')
                          else f"{int(prev_limit)+1}–{int(limit)}")
            slab_breakdown.append({
                "slab"         : slab_label,
                "units"        : round(slab_units, 3),
                "rate_per_unit": rate,
                "charge_inr"   : round(charge, 2),
            })

        remaining  -= slab_units
        prev_limit  = limit if limit != float('inf') else prev_limit

    fuel_adj = monthly_kwh * FUEL_ADJUSTMENT_PER_UNIT
    total    = energy_charge + fuel_adj + FIXED_CHARGE_PER_MONTH

    return {
        "monthly_kwh"        : round(monthly_kwh, 3),
        "energy_charge"      : round(energy_charge, 2),
        "fuel_adjustment"    : round(fuel_adj, 2),
        "fixed_charge"       : FIXED_CHARGE_PER_MONTH,
        "total_bill"         : round(total, 2),
        "avg_tariff_per_unit": round(total / monthly_kwh, 4) if monthly_kwh > 0 else 0,
        "slab_breakdown"     : slab_breakdown,
    }


# ===========================================================================
# SYSTEM COST ESTIMATOR
# ===========================================================================
def calculate_system_cost(solar_kw: float, battery_kwh: float) -> dict:
    solar_cost   = solar_kw    * SOLAR_COST_PER_KW
    battery_cost = battery_kwh * BATTERY_COST_PER_KWH
    total_cost   = solar_cost + battery_cost + INSTALLATION_FIXED
    annual_maint = total_cost * MAINTENANCE_RATE

    return {
        "solar_kw"            : round(solar_kw, 2),
        "battery_kwh"         : round(battery_kwh, 2),
        "solar_cost_inr"      : round(solar_cost, 2),
        "battery_cost_inr"    : round(battery_cost, 2),
        "installation_inr"    : INSTALLATION_FIXED,
        "total_system_cost"   : round(total_cost, 2),
        "annual_maintenance"  : round(annual_maint, 2),
    }


# ===========================================================================
# NPV CALCULATOR
# ===========================================================================
def calculate_npv(annual_savings, system_cost, annual_maintenance,
                  discount_rate=DISCOUNT_RATE, years=SYSTEM_LIFETIME_YEARS,
                  inflation=ELECTRICITY_INFLATION) -> dict:
    npv               = -system_cost
    cumulative        = [-round(system_cost, 2)]
    annual_cash_flows = []

    for yr in range(1, years + 1):
        inflated_savings = annual_savings * ((1 + inflation) ** yr)
        net_cash         = inflated_savings - annual_maintenance
        discounted       = net_cash / ((1 + discount_rate) ** yr)
        npv             += discounted
        cumulative.append(round(npv, 2))
        annual_cash_flows.append({
            "year"           : yr,
            "savings_inr"    : round(inflated_savings, 2),
            "net_cash_flow"  : round(net_cash, 2),
            "discounted_cf"  : round(discounted, 2),
            "cumulative_npv" : round(npv, 2),
        })

    irr_approx = round((annual_savings / system_cost) * 100, 2) if system_cost > 0 else 0
    return {
        "npv"               : round(npv, 2),
        "irr_approx_pct"    : irr_approx,
        "cumulative_cash_flow": cumulative,
        "annual_cash_flows" : annual_cash_flows,
        "years"             : years,
    }


# ===========================================================================
# PAYBACK PERIOD
# ===========================================================================
def calculate_payback(system_cost, annual_savings, annual_maintenance) -> float:
    net_annual = annual_savings - annual_maintenance
    if net_annual <= 0:
        return float('inf')
    return round(system_cost / net_annual, 2)


# ===========================================================================
# 3-SCENARIO COMPARISON ENGINE
# ===========================================================================
def compare_scenarios(monthly_kwh, solar_kw, battery_kwh,
                      annual_solar_kwh, annual_grid_kwh) -> dict:
    grid_bill        = calculate_monthly_bill(monthly_kwh)
    annual_grid_cost = grid_bill["total_bill"] * 12

    monthly_grid_solar = annual_grid_kwh / 12
    solar_bill         = calculate_monthly_bill(monthly_grid_solar)
    annual_solar_cost  = solar_bill["total_bill"] * 12

    sys_cost_data  = calculate_system_cost(solar_kw, battery_kwh)
    system_cost    = sys_cost_data["total_system_cost"]
    annual_maint   = sys_cost_data["annual_maintenance"]
    annual_savings = annual_grid_cost - annual_solar_cost

    npv_data  = calculate_npv(annual_savings, system_cost, annual_maint)
    payback   = calculate_payback(system_cost, annual_savings, annual_maint)

    annual_baseline  = monthly_kwh * 12
    self_sufficiency = min(100.0,
        (annual_solar_kwh / annual_baseline * 100) if annual_baseline > 0 else 0)
    solar_coverage   = min(100.0,
        ((annual_baseline - annual_grid_kwh) / annual_baseline * 100)
        if annual_baseline > 0 else 0)

    return {
        "grid_only": {
            "label"               : "Grid Only",
            "monthly_kwh"         : round(monthly_kwh, 2),
            "monthly_bill_inr"    : grid_bill["total_bill"],
            "annual_cost_inr"     : round(annual_grid_cost, 2),
            "self_sufficiency_pct": 0.0,
            "solar_coverage_pct"  : 0.0,
            "system_cost_inr"     : 0,
            "annual_savings_inr"  : 0,
            "npv_inr"             : round(-annual_grid_cost * 25, 2),
            "payback_years"       : None,
            "co2_kg_per_year"     : round(annual_baseline * 0.82, 1),
        },
        "grid_plus_solar": {
            "label"               : "Grid + Solar + Battery",
            "monthly_kwh"         : round(monthly_grid_solar, 2),
            "monthly_bill_inr"    : solar_bill["total_bill"],
            "annual_cost_inr"     : round(annual_solar_cost, 2),
            "self_sufficiency_pct": round(self_sufficiency, 1),
            "solar_coverage_pct"  : round(solar_coverage, 1),
            "system_cost_inr"     : round(system_cost, 2),
            "annual_savings_inr"  : round(annual_savings, 2),
            "monthly_savings_inr" : round(annual_savings / 12, 2),
            "npv_inr"             : npv_data["npv"],
            "payback_years"       : payback,
            "co2_kg_per_year"     : round(annual_grid_kwh * 0.82, 1),
            "co2_saved_per_year"  : round((annual_baseline - annual_grid_kwh) * 0.82, 1),
            "npv_cash_flow"       : npv_data["cumulative_cash_flow"],
            "irr_approx_pct"      : npv_data["irr_approx_pct"],
        },
        "system_breakdown"  : sys_cost_data,
        "recommendation"    : _make_recommendation(payback, self_sufficiency, npv_data["npv"]),
        "tariff_info"       : "BESCOM Karnataka domestic tariff (LT-2A, 2024-25)",
    }


def _make_recommendation(payback, self_sufficiency, npv) -> dict:
    if payback != float('inf') and payback < 5 and npv > 0:
        badge  = "HIGHLY RECOMMENDED ✅"
        choice = "grid_plus_solar"
        reason = (f"Excellent investment — payback in just {payback:.1f} years "
                  f"with positive NPV of ₹{npv:,.0f}.")
        color  = "#22c55e"
    elif payback != float('inf') and payback < 8 and npv > 0:
        badge  = "RECOMMENDED ✅"
        choice = "grid_plus_solar"
        reason = f"Good investment — payback in {payback:.1f} years, NPV ₹{npv:,.0f}."
        color  = "#14b8a6"
    elif npv > 0:
        badge  = "WORTH CONSIDERING 🤔"
        choice = "grid_plus_solar"
        reason = f"Positive NPV of ₹{npv:,.0f} over 25 years."
        color  = "#f59e0b"
    else:
        badge  = "REVIEW SYSTEM SIZE ⚠️"
        choice = "grid_only"
        reason = "System cost exceeds lifetime savings. Consider a smaller system."
        color  = "#f97316"

    return {"choice": choice, "badge": badge, "reason": reason, "color": color}


# ===========================================================================
# SELF-TEST
# ===========================================================================
if __name__ == "__main__":
    print("=== Budget Package Lookup ===")
    for budget in [40_000, 55_000, 1_00_000, 2_00_000, 3_50_000, 6_00_000]:
        r = get_package_for_budget(budget)
        if r["feasible"]:
            p = r["package"]
            print(f"  ₹{budget:>8,.0f}  →  {p['emoji']} {p['name']:8s}  "
                  f"{p['solar_kw']} kW + {p['battery_kwh']} kWh  "
                  f"Cost ₹{r['cost_after_subsidy']:,.0f}")
        else:
            print(f"  ₹{budget:>8,.0f}  →  ❌ {r['message']}")

    print("\n=== Monthly Bill (300 kWh) ===")
    b = calculate_monthly_bill(300)
    for s in b["slab_breakdown"]:
        print(f"  {s['slab']:10s}  {s['units']:6.1f} u × ₹{s['rate_per_unit']} = ₹{s['charge_inr']:.2f}")
    print(f"  TOTAL : ₹{b['total_bill']}")
