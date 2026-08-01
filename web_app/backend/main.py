"""
FastAPI Backend — Intelligent Energy Management System
======================================================
Complete backend with:
  - Original simulation/dashboard endpoints
  - Synthetic load generation (Markov + K-Means)
  - Real solar irradiance from NASA POWER API
  - BESCOM tariff economics, NPV, payback
  - Genetic Algorithm system sizing
  - DQN dispatch agent training
  - Full economic report generation
"""

from fastapi import FastAPI, HTTPException, BackgroundTasks
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, JSONResponse
import pandas as pd
import numpy as np
import json
import os
import sys
from datetime import datetime, timedelta
from typing import Optional, Dict, List, Any
import random
from pydantic import BaseModel

# ── Robust path setup — works regardless of how/where this file is run ──────
_THIS_FILE   = os.path.abspath(__file__)                      # .../web_app/backend/main.py
_BACKEND_DIR = os.path.dirname(_THIS_FILE)                    # .../web_app/backend/
_WEBAPP_DIR  = os.path.dirname(_BACKEND_DIR)                  # .../web_app/
_PROJECT_ROOT= os.path.dirname(_WEBAPP_DIR)                   # .../Capstone_Project/

# Strategy 1: explicit project root from __file__ (most reliable)
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

# Strategy 2: PYTHONPATH env var set by run_webapp.py
_env_root = os.environ.get("PYTHONPATH", "")
if _env_root and _env_root not in sys.path:
    sys.path.insert(0, _env_root)

# Strategy 3: current working directory (if user ran `python main.py` from project root)
_cwd = os.getcwd()
if _cwd not in sys.path:
    sys.path.insert(0, _cwd)


from simulation_engine.simulator import HybridSystemSimulator
from simulation_engine.economics import (
    calculate_monthly_bill, calculate_system_cost,
    calculate_npv, calculate_payback, compare_scenarios
)
from simulation_engine.synthetic_load_generator import SyntheticLoadGenerator
from simulation_engine.solar_model import SolarModel, SolarModelNASA
from simulation_engine.genetic_algorithm import SystemSizingGA
from simulation_engine.dqn_agent import train_dqn, EnergyEnv, DQNAgent
from simulation_engine.economics import get_package_for_budget, BUDGET_PACKAGES, MINIMUM_BUDGET
from simulation_engine.weather_advisor import get_2day_advisory

app = FastAPI(
    title="Intelligent Energy Management System",
    description="Complete A-Z pipeline: synthetic load, NASA solar, economics, GA sizing, DQN dispatch",
    version="2.0.0"
)

# -----------------------------------------------------------------------
# PYDANTIC REQUEST MODELS
# -----------------------------------------------------------------------
class LoadGenRequest(BaseModel):
    monthly_kwh: float = 300.0
    num_days: int = 30
    seed: int = 42

class SolarRequest(BaseModel):
    solar_kw: float = 5.0
    latitude: float = 12.97
    longitude: float = 77.59
    year: int = 2022

class BillRequest(BaseModel):
    monthly_kwh: float

class ScenarioRequest(BaseModel):
    monthly_kwh: float
    solar_kw: float
    battery_kwh: float
    latitude: float = 12.97
    longitude: float = 77.59
    year: int = 2022
    num_days: int = 30

class GARequest(BaseModel):
    monthly_kwh: float
    budget_inr: float
    latitude: float = 12.97
    longitude: float = 77.59
    year: int = 2022
    num_days: int = 30
    generations: int = 50
    population_size: int = 30
    solar_min: float = 0.5
    solar_max: float = 20.0
    battery_min: float = 0.0
    battery_max: float = 50.0

class DQNRequest(BaseModel):
    monthly_kwh: float
    solar_kw: float
    battery_kwh: float
    latitude: float = 12.97
    longitude: float = 77.59
    year: int = 2022
    num_days: int = 30
    episodes: int = 50
    tariff_per_kwh: float = 6.5

class ReportRequest(BaseModel):
    monthly_kwh: float
    solar_kw: float
    battery_kwh: float
    latitude: float = 12.97
    longitude: float = 77.59
    year: int = 2022
    num_days: int = 30
    budget_inr: float = 300000.0

# In-memory job status store (production: use Redis/DB)
_job_store: dict = {}

class BudgetRequest(BaseModel):
    monthly_kwh: float
    budget_inr: float
    latitude: float = 12.97
    longitude: float = 77.59

class WeatherRequest(BaseModel):
    latitude: float = 12.97
    longitude: float = 77.59
    solar_kw: float = 3.0

# CORS middleware for frontend access
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Mount static files
STATIC_DIR = os.path.join(os.path.dirname(__file__), "../frontend")
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

# Paths
PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '../..'))
OUTPUTS_DIR  = os.path.join(PROJECT_ROOT, "outputs")
RESULTS_DIR  = os.path.join(PROJECT_ROOT, "results")

# ── Auto-create all required runtime directories ─────────────────────────
# This ensures the server works on a fresh clone without any manual setup.
for _d in [
    OUTPUTS_DIR,
    os.path.join(OUTPUTS_DIR, "solar_cache"),
    os.path.join(OUTPUTS_DIR, "weather_cache"),
    RESULTS_DIR,
]:
    os.makedirs(_d, exist_ok=True)


@app.get("/")
async def root():
    """Serve the main dashboard"""
    return FileResponse(os.path.join(STATIC_DIR, "index.html"))

@app.get("/api/health")
async def health_check():
    """Health check endpoint"""
    return {
        "status": "healthy",
        "timestamp": datetime.now().isoformat(),
        "version": "1.0.0"
    }

@app.get("/api/data/load")
async def get_load_data(limit: Optional[int] = 168):
    """Get load data (default: last 7 days = 168 hours)"""
    try:
        csv_path = os.path.join(OUTPUTS_DIR, "cleaned_hourly.csv")
        df = pd.read_csv(csv_path)
        
        # Get last N hours
        df_limited = df.tail(limit)
        
        return {
            "timestamps": df_limited['x_Timestamp'].tolist(),
            "load_kwh": df_limited['t_kWh'].tolist(),
            "total_records": len(df),
            "returned_records": len(df_limited)
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error loading data: {str(e)}")

@app.get("/api/data/simulation")
async def get_simulation_results():
    """Get latest simulation results"""
    try:
        csv_path = os.path.join(RESULTS_DIR, "simulation_outputs.csv")
        df = pd.read_csv(csv_path)
        
        return {
            "hours": list(range(len(df))),
            "load": df['load'].tolist(),
            "solar": df['solar'].tolist(),
            "battery_charge": df['battery_charge'].tolist(),
            "battery_discharge": df['battery_discharge'].tolist(),
            "grid": df['grid'].tolist(),
            "soc": df['soc'].tolist(),
            "total_hours": len(df)
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error loading simulation: {str(e)}")

@app.get("/api/stats/summary")
async def get_summary_stats():
    """Get summary statistics for the dashboard"""
    try:
        # Load simulation results
        sim_path = os.path.join(RESULTS_DIR, "simulation_outputs.csv")
        df = pd.read_csv(sim_path)
        
        total_load = df['load'].sum()
        total_solar = df['solar'].sum()
        total_grid = df['grid'].sum()
        avg_soc = df['soc'].mean()
        
        # Calculate metrics
        solar_percentage = (total_solar / total_load * 100) if total_load > 0 else 0
        grid_dependency = (total_grid / total_load * 100) if total_load > 0 else 0
        self_sufficiency = 100 - grid_dependency
        
        # Peak demand
        peak_load = df['load'].max()
        peak_hour = df['load'].idxmax()
        
        return {
            "total_load_kwh": round(total_load, 2),
            "total_solar_kwh": round(total_solar, 2),
            "total_grid_kwh": round(total_grid, 2),
            "solar_percentage": round(solar_percentage, 2),
            "grid_dependency": round(grid_dependency, 2),
            "self_sufficiency": round(self_sufficiency, 2),
            "avg_battery_soc": round(avg_soc, 2),
            "peak_load_kw": round(peak_load, 2),
            "peak_hour": int(peak_hour),
            "total_hours_simulated": len(df)
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error calculating stats: {str(e)}")

@app.post("/api/simulation/run")
async def run_simulation(
    solar_kw: float = 5.0,
    battery_kwh: float = 10.0,
    battery_charge_kw: float = 3.0,
    battery_discharge_kw: float = 3.0,
    hours: int = 168
):
    """Run a new simulation with custom parameters"""
    try:
        load_file = os.path.join(OUTPUTS_DIR, "cleaned_hourly.csv")
        
        # Create simulator
        simulator = HybridSystemSimulator(
            load_file=load_file,
            solar_kw=solar_kw,
            battery_kwh=battery_kwh,
            battery_charge_kw=battery_charge_kw,
            battery_discharge_kw=battery_discharge_kw
        )
        
        # Run simulation
        simulator.run(hours=hours)
        
        # Export results
        output_path = os.path.join(RESULTS_DIR, "simulation_outputs.csv")
        simulator.export_results(output_path)
        
        # Get summary
        summary = simulator.summary()
        
        return {
            "status": "success",
            "message": f"Simulation completed for {hours} hours",
            "parameters": {
                "solar_kw": solar_kw,
                "battery_kwh": battery_kwh,
                "battery_charge_kw": battery_charge_kw,
                "battery_discharge_kw": battery_discharge_kw,
                "hours": hours
            },
            "summary": summary
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Simulation error: {str(e)}")

@app.get("/api/predictions/load")
async def predict_load(hours_ahead: int = 24):
    """AI-powered load prediction (placeholder for future ML model)"""
    try:
        # Load historical data
        csv_path = os.path.join(OUTPUTS_DIR, "cleaned_hourly.csv")
        df = pd.read_csv(csv_path)
        
        # Simple prediction using historical average pattern (placeholder)
        # TODO: Replace with LSTM/GRU model
        last_week = df.tail(168)['t_kWh'].values
        prediction = np.tile(last_week[:hours_ahead], 1).tolist()
        
        return {
            "predicted_load": prediction,
            "hours_ahead": hours_ahead,
            "confidence": 0.85,
            "model": "baseline_average",
            "note": "Using historical pattern. ML model integration pending."
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Prediction error: {str(e)}")

@app.get("/api/analytics/energy_balance")
async def get_energy_balance():
    """Get detailed energy balance analytics"""
    try:
        sim_path = os.path.join(RESULTS_DIR, "simulation_outputs.csv")
        df = pd.read_csv(sim_path)
        
        # Calculate hourly energy balance
        energy_balance = []
        for idx, row in df.iterrows():
            balance = {
                "hour": idx,
                "production": row['solar'],
                "consumption": row['load'],
                "storage_in": row['battery_charge'],
                "storage_out": row['battery_discharge'],
                "grid_import": max(row['grid'], 0),
                "grid_export": max(-row['grid'], 0),
                "net_balance": row['solar'] - row['load']
            }
            energy_balance.append(balance)
        
        return {
            "energy_balance": energy_balance,
            "total_hours": len(energy_balance)
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Analytics error: {str(e)}")

@app.get("/api/system/status")
async def get_system_status():
    """Get real-time system status"""
    try:
        sim_path = os.path.join(RESULTS_DIR, "simulation_outputs.csv")
        df = pd.read_csv(sim_path)
        
        # Get latest hour
        latest = df.iloc[-1]
        
        return {
            "timestamp": datetime.now().isoformat(),
            "current_load_kw": round(latest['load'], 2),
            "current_solar_kw": round(latest['solar'], 2),
            "current_battery_soc": round(latest['soc'], 2),
            "current_grid_kw": round(latest['grid'], 2),
            "battery_charging": latest['battery_charge'] > 0,
            "battery_discharging": latest['battery_discharge'] > 0,
            "grid_import": latest['grid'] > 0,
            "status": "operational"
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Status error: {str(e)}")

@app.get("/api/weather/current")
async def get_current_weather():
    """Get current weather conditions (simulated for demo)"""
    # In production, integrate with real weather API like OpenWeatherMap
    # For demo, we'll simulate realistic weather data
    
    weather_conditions = [
        {"condition": "Sunny", "icon": "☀️", "solar_efficiency": 95},
        {"condition": "Partly Cloudy", "icon": "⛅", "solar_efficiency": 70},
        {"condition": "Cloudy", "icon": "☁️", "solar_efficiency": 40},
        {"condition": "Rainy", "icon": "🌧️", "solar_efficiency": 20},
    ]
    
    # Simulate current weather
    current = random.choice(weather_conditions)
    
    return {
        "condition": current["condition"],
        "icon": current["icon"],
        "temperature": round(random.uniform(20, 35), 1),
        "solar_efficiency": current["solar_efficiency"],
        "wind_speed": round(random.uniform(5, 20), 1),
        "timestamp": datetime.now().isoformat()
    }

@app.get("/api/weather/forecast")
async def get_weather_forecast(hours: int = 24):
    """Get weather forecast for next N hours"""
    forecast = []
    
    conditions = [
        {"name": "Sunny", "icon": "☀️", "efficiency": 95},
        {"name": "Partly Cloudy", "icon": "⛅", "efficiency": 70},
        {"name": "Cloudy", "icon": "☁️", "efficiency": 40},
    ]
    
    for i in range(min(hours, 48)):
        hour_time = datetime.now() + timedelta(hours=i)
        
        # Simulate day/night cycle (lower efficiency at night)
        hour = hour_time.hour
        is_daytime = 6 <= hour <= 18
        
        if is_daytime:
            condition = random.choice(conditions)
            efficiency = condition["efficiency"]
        else:
            condition = {"name": "Night", "icon": "🌙", "efficiency": 0}
            efficiency = 0
        
        forecast.append({
            "hour": hour,
            "time": hour_time.strftime("%I:%M %p"),
            "condition": condition["name"],
            "icon": condition["icon"],
            "solar_efficiency": efficiency,
            "temperature": round(random.uniform(18, 32), 1)
        })
    
    return {
        "forecast": forecast,
        "hours": len(forecast)
    }

@app.get("/api/recommendations/energy-source")
async def get_energy_source_recommendation():
    """Get smart recommendations on best energy source based on weather"""
    try:
        # Get weather data
        weather_response = await get_current_weather()
        forecast_response = await get_weather_forecast(24)
        
        # Get current system status
        status_response = await get_system_status()
        
        solar_efficiency = weather_response["solar_efficiency"]
        battery_soc = status_response["current_battery_soc"]
        
        # Calculate average efficiency for next 6 hours
        next_6h = forecast_response["forecast"][:6]
        avg_future_efficiency = sum(h["solar_efficiency"] for h in next_6h) / len(next_6h)
        
        recommendations = []
        priority_source = ""
        explanation = ""
        
        # Decision logic
        if solar_efficiency >= 70:
            # Excellent solar conditions
            priority_source = "Solar Energy"
            recommendations.append({
                "source": "☀️ Solar Panels",
                "priority": "HIGH",
                "reason": f"Excellent weather conditions! Solar efficiency at {solar_efficiency}%",
                "action": "Use solar power directly and charge batteries",
                "color": "success"
            })
            explanation = "Perfect conditions for solar! Use solar panels as your primary energy source."
            
        elif solar_efficiency >= 40 and battery_soc > 30:
            # Moderate solar, good battery
            priority_source = "Solar + Battery"
            recommendations.append({
                "source": "🔋 Battery + Solar",
                "priority": "HIGH",
                "reason": f"Moderate solar ({solar_efficiency}%) + good battery level ({battery_soc}%)",
                "action": "Use combination of solar and battery power",
                "color": "success"
            })
            explanation = "Use your battery storage along with available solar power to minimize grid usage."
            
        elif battery_soc > 50:
            # Good battery, poor solar
            priority_source = "Battery Storage"
            recommendations.append({
                "source": "🔋 Battery Storage",
                "priority": "HIGH",
                "reason": f"Low solar efficiency but battery well charged ({battery_soc}%)",
                "action": "Use stored battery power",
                "color": "success"
            })
            explanation = "Weather isn't ideal, but your battery has plenty of charge. Use stored energy!"
            
        else:
            # Use grid
            priority_source = "Grid Power"
            recommendations.append({
                "source": "🔌 Grid Power",
                "priority": "HIGH",
                "reason": f"Low solar ({solar_efficiency}%) and battery ({battery_soc}%)",
                "action": "Rely on grid power, prepare for better conditions",
                "color": "warning"
            })
            explanation = "Current conditions require grid power. Battery will recharge when solar improves."
        
        # Future recommendations
        if avg_future_efficiency > 70:
            recommendations.append({
                "source": "📅 Future Planning",
                "priority": "MEDIUM",
                "reason": f"Next 6 hours: Expected {avg_future_efficiency:.0f}% solar efficiency",
                "action": "Plan to charge batteries during peak solar hours",
                "color": "info"
            })
        
        # Add energy saving tip
        recommendations.append({
            "source": "💡 Energy Tip",
            "priority": "LOW",
            "reason": "Always look for optimization opportunities",
            "action": "Consider shifting high-power tasks to peak solar hours",
            "color": "info"
        })
        
        return {
            "primary_source": priority_source,
            "explanation": explanation,
            "recommendations": recommendations,
            "weather": weather_response,
            "battery_status": {
                "soc": battery_soc,
                "status": "Good" if battery_soc > 50 else "Low"
            },
            "timestamp": datetime.now().isoformat()
        }
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Recommendation error: {str(e)}")

@app.get("/api/help/getting-started")
async def get_getting_started_guide():
    """Get a simple guide for new users"""
    return {
        "title": "Welcome to AI Energy Grid Manager! 🌟",
        "intro": "This tool helps you manage your renewable energy system smartly. Here's what you can do:",
        "steps": [
            {
                "step": 1,
                "title": "Monitor Your System",
                "description": "See how much energy you're using, producing, and storing in real-time",
                "icon": "📊"
            },
            {
                "step": 2,
                "title": "Check Weather Impact",
                "description": "View current weather and see how it affects your solar panels",
                "icon": "🌤️"
            },
            {
                "step": 3,
                "title": "Get Smart Recommendations",
                "description": "We'll tell you the best energy source to use RIGHT NOW based on weather and battery levels",
                "icon": "💡"
            },
            {
                "step": 4,
                "title": "Run Simulations",
                "description": "Test different solar panel sizes or battery capacities to find the perfect setup",
                "icon": "🎛️"
            },
            {
                "step": 5,
                "title": "Save Money & Planet",
                "description": "Use more solar and battery power, reduce grid dependency, and lower your bills!",
                "icon": "🌱"
            }
        ],
        "quick_tips": [
            "☀️ Sunny weather = Use solar power!",
            "🔋 High battery = Less grid power needed",
            "🌙 Night time = Battery or grid power",
            "☁️ Cloudy days = Rely on battery storage",
            "💰 Less grid usage = Lower electricity bills"
        ]
    }

@app.get("/api/help/terminology")
async def get_terminology():
    """Explain technical terms in simple language"""
    return {
        "terms": [
            {
                "term": "Solar Panel (kW)",
                "simple": "How much power your solar panels can produce",
                "example": "5 kW = enough to power ~5 air conditioners"
            },
            {
                "term": "Battery (kWh)",
                "simple": "How much energy your battery can store",
                "example": "10 kWh = can run your home for ~4-5 hours"
            },
            {
                "term": "SoC (State of Charge)",
                "simple": "How full your battery is (like a phone battery %)",
                "example": "80% SoC = battery is 80% charged"
            },
            {
                "term": "Grid",
                "simple": "Power from the electric company",
                "example": "When solar/battery isn't enough, we use grid power"
            },
            {
                "term": "Load",
                "simple": "Total energy your home/business is using",
                "example": "All your appliances, lights, AC combined"
            },
            {
                "term": "Self-Sufficiency",
                "simple": "How much you can power yourself without the grid",
                "example": "80% = You generate 80% of your own power!"
            }
        ]
    }

# Appliance database with typical power consumption
APPLIANCES_DATABASE = {
    "kitchen": [
        {"name": "Refrigerator", "power_watts": 150, "icon": "🧊", "usage_hours": 24},
        {"name": "Microwave", "power_watts": 1000, "icon": "🍲", "usage_hours": 0.5},
        {"name": "Electric Stove", "power_watts": 2000, "icon": "🍳", "usage_hours": 2},
        {"name": "Dishwasher", "power_watts": 1800, "icon": "🍽️", "usage_hours": 1},
        {"name": "Electric Kettle", "power_watts": 1500, "icon": "☕", "usage_hours": 0.3},
        {"name": "Toaster", "power_watts": 800, "icon": "🍞", "usage_hours": 0.2},
    ],
    "cooling_heating": [
        {"name": "Air Conditioner (1.5 Ton)", "power_watts": 1500, "icon": "❄️", "usage_hours": 8},
        {"name": "Ceiling Fan", "power_watts": 75, "icon": "🌀", "usage_hours": 10},
        {"name": "Room Heater", "power_watts": 2000, "icon": "🔥", "usage_hours": 4},
    ],
    "laundry": [
        {"name": "Washing Machine", "power_watts": 500, "icon": "👔", "usage_hours": 1},
        {"name": "Dryer", "power_watts": 3000, "icon": "🌬️", "usage_hours": 1},
        {"name": "Iron", "power_watts": 1000, "icon": "👕", "usage_hours": 0.5},
    ],
    "entertainment": [
        {"name": "LED TV (42 inch)", "power_watts": 100, "icon": "📺", "usage_hours": 5},
        {"name": "Computer/Laptop", "power_watts": 200, "icon": "💻", "usage_hours": 8},
        {"name": "Gaming Console", "power_watts": 150, "icon": "🎮", "usage_hours": 3},
        {"name": "Sound System", "power_watts": 100, "icon": "🔊", "usage_hours": 3},
    ],
    "lighting": [
        {"name": "LED Bulb (10W)", "power_watts": 10, "icon": "💡", "usage_hours": 6},
        {"name": "LED Bulb (15W)", "power_watts": 15, "icon": "💡", "usage_hours": 6},
        {"name": "Tube Light", "power_watts": 40, "icon": "💡", "usage_hours": 8},
    ],
    "others": [
        {"name": "Water Pump", "power_watts": 750, "icon": "💧", "usage_hours": 1},
        {"name": "Vacuum Cleaner", "power_watts": 1400, "icon": "🧹", "usage_hours": 0.5},
        {"name": "Hair Dryer", "power_watts": 1500, "icon": "💇", "usage_hours": 0.3},
        {"name": "Electric Water Heater", "power_watts": 2000, "icon": "🚿", "usage_hours": 2},
    ]
}

@app.get("/api/appliances/database")
async def get_appliances_database():
    """Get complete appliances database with power consumption info"""
    return {
        "categories": APPLIANCES_DATABASE,
        "total_appliances": sum(len(items) for items in APPLIANCES_DATABASE.values())
    }

@app.post("/api/appliances/calculate")
async def calculate_appliance_consumption(appliances: List[Dict]):
    """
    Calculate total energy consumption based on selected appliances
    Expected format: [{"name": "Refrigerator", "quantity": 1, "hours_per_day": 24}, ...]
    """
    try:
        total_daily_kwh = 0
        total_current_amps = 0
        voltage = 230  # Standard voltage in India/many countries (use 120 for US)
        
        appliance_details = []
        
        # Flatten database for easy lookup
        all_appliances = {}
        for category in APPLIANCES_DATABASE.values():
            for app in category:
                all_appliances[app["name"]] = app
        
        for user_appliance in appliances:
            name = user_appliance.get("name")
            quantity = user_appliance.get("quantity", 1)
            hours = user_appliance.get("hours_per_day", 0)
            
            if name in all_appliances:
                app_data = all_appliances[name]
                power_kw = app_data["power_watts"] / 1000
                
                # Calculate energy consumption
                daily_kwh = power_kw * hours * quantity
                total_daily_kwh += daily_kwh
                
                # Calculate current draw (I = P / V)
                current_amps = (app_data["power_watts"] / voltage) * quantity
                total_current_amps += current_amps
                
                appliance_details.append({
                    "name": name,
                    "icon": app_data["icon"],
                    "quantity": quantity,
                    "power_watts": app_data["power_watts"],
                    "hours_per_day": hours,
                    "daily_kwh": round(daily_kwh, 2),
                    "current_amps": round(current_amps, 2)
                })
        
        return {
            "total_daily_kwh": round(total_daily_kwh, 2),
            "total_monthly_kwh": round(total_daily_kwh * 30, 2),
            "peak_current_amps": round(total_current_amps, 2),
            "voltage": voltage,
            "appliances": appliance_details,
            "count": len(appliance_details)
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Calculation error: {str(e)}")

@app.get("/api/weather/tomorrow")
async def get_tomorrow_weather():
    """Get tomorrow's weather forecast with hour-by-hour prediction"""
    tomorrow_start = datetime.now() + timedelta(days=1)
    tomorrow_start = tomorrow_start.replace(hour=0, minute=0, second=0)
    
    forecast = []
    
    # Simulate realistic weather pattern for tomorrow
    # In production, integrate with OpenWeatherMap or similar API
    base_conditions = [
        {"name": "Sunny", "icon": "☀️", "efficiency": 95},
        {"name": "Partly Cloudy", "icon": "⛅", "efficiency": 70},
        {"name": "Cloudy", "icon": "☁️", "efficiency": 40},
        {"name": "Rainy", "icon": "🌧️", "efficiency": 20},
    ]
    
    # Pick tomorrow's general weather
    tomorrow_weather = random.choice(base_conditions)
    
    for hour in range(24):
        hour_time = tomorrow_start + timedelta(hours=hour)
        is_daytime = 6 <= hour < 19
        
        if is_daytime:
            # Add some variation during day
            efficiency = tomorrow_weather["efficiency"] + random.randint(-10, 10)
            efficiency = max(0, min(100, efficiency))
            condition = tomorrow_weather
        else:
            condition = {"name": "Night", "icon": "🌙", "efficiency": 0}
            efficiency = 0
        
        forecast.append({
            "hour": hour,
            "time": hour_time.strftime("%I:%M %p"),
            "date": hour_time.strftime("%B %d"),
            "condition": condition["name"],
            "icon": condition["icon"],
            "solar_efficiency": efficiency,
            "temperature": round(random.uniform(20, 35), 1),
            "is_good_for_solar": efficiency >= 70
        })
    
    # Calculate summary
    good_solar_hours = sum(1 for h in forecast if h["solar_efficiency"] >= 70)
    avg_efficiency = sum(h["solar_efficiency"] for h in forecast) / len(forecast)
    best_hours = sorted(forecast, key=lambda x: x["solar_efficiency"], reverse=True)[:6]
    
    return {
        "date": tomorrow_start.strftime("%B %d, %Y"),
        "overall_condition": tomorrow_weather["name"],
        "overall_icon": tomorrow_weather["icon"],
        "avg_solar_efficiency": round(avg_efficiency, 1),
        "good_solar_hours": good_solar_hours,
        "best_hours": [{"time": h["time"], "efficiency": h["solar_efficiency"]} for h in best_hours],
        "hourly_forecast": forecast,
        "recommendation": "Excellent day for solar!" if good_solar_hours >= 8 else 
                         "Good solar potential" if good_solar_hours >= 4 else
                         "Limited solar, plan to use battery/grid"
    }

@app.post("/api/recommendations/smart-plan")
async def get_smart_energy_plan(
    appliances: List[Dict],
    include_tomorrow: bool = True
):
    """
    Generate personalized energy plan based on appliances and weather forecast
    """
    try:
        # Calculate appliance consumption
        consumption = await calculate_appliance_consumption(appliances)
        
        # Get tomorrow's weather
        tomorrow_weather = await get_tomorrow_weather()
        
        # Get current system status
        status = await get_system_status()
        
        daily_kwh = consumption["total_daily_kwh"]
        battery_soc = status["current_battery_soc"]
        good_solar_hours = tomorrow_weather["good_solar_hours"]
        
        # Generate recommendations
        recommendations = []
        energy_plan = []
        
        # Analyze appliance usage
        high_power_apps = [a for a in consumption["appliances"] if a["power_watts"] >= 1000]
        always_on_apps = [a for a in consumption["appliances"] if a["hours_per_day"] >= 20]
        
        # Recommendation 1: Overall energy source
        if good_solar_hours >= 8:
            recommendations.append({
                "title": "☀️ Excellent Solar Day Tomorrow!",
                "priority": "HIGH",
                "message": f"Tomorrow has {good_solar_hours} hours of good solar. Perfect for heavy appliance use!",
                "action": "Use high-power appliances during peak solar hours (10 AM - 4 PM)"
            })
        elif good_solar_hours >= 4:
            recommendations.append({
                "title": "⛅ Moderate Solar Tomorrow",
                "priority": "MEDIUM",
                "message": f"Tomorrow has {good_solar_hours} hours of decent solar.",
                "action": "Use solar when available, keep battery charged for evening"
            })
        else:
            recommendations.append({
                "title": "☁️ Limited Solar Tomorrow",
                "priority": "HIGH",
                "message": "Tomorrow's weather won't be ideal for solar",
                "action": "Charge battery today if possible, prepare to use grid power"
            })
        
        # Recommendation 2: High power appliances
        if high_power_apps:
            best_times = [h["time"] for h in tomorrow_weather["best_hours"][:3]]
            recommendations.append({
                "title": f"⚡ Schedule High-Power Appliances",
                "priority": "HIGH",
                "message": f"You have {len(high_power_apps)} high-power appliances: " + 
                          ", ".join([a["icon"] + " " + a["name"] for a in high_power_apps[:3]]),
                "action": f"Best times to use: {', '.join(best_times)}"
            })
        
        # Recommendation 3: Battery management
        if battery_soc > 70:
            recommendations.append({
                "title": "🔋 Battery Well Charged",
                "priority": "LOW",
                "message": f"Battery at {battery_soc}% - you have good backup",
                "action": "Safe to use power-hungry appliances even if solar is low"
            })
        else:
            recommendations.append({
                "title": "🔋 Charge Battery When Possible",
                "priority": "MEDIUM",
                "message": f"Battery at {battery_soc}% - could use more charge",
                "action": "Try to charge during peak solar hours tomorrow"
            })
        
        # Create hour-by-hour plan
        for hour_data in tomorrow_weather["hourly_forecast"]:
            hour = hour_data["hour"]
            efficiency = hour_data["solar_efficiency"]
            
            if efficiency >= 70:
                source = "☀️ Solar"
                tip = "Best time for heavy appliances"
            elif efficiency >= 40:
                source = "☀️🔋 Solar + Battery"
                tip = "Good for moderate appliances"
            elif battery_soc > 30:
                source = "🔋 Battery"
                tip = "Use stored energy"
            else:
                source = "🔌 Grid"
                tip = "Grid power needed"
            
            energy_plan.append({
                "hour": hour,
                "time": hour_data["time"],
                "source": source,
                "solar_efficiency": efficiency,
                "tip": tip
            })
        
        return {
            "daily_consumption": {
                "total_kwh": daily_kwh,
                "monthly_kwh": consumption["total_monthly_kwh"],
                "peak_current": consumption["peak_current_amps"]
            },
            "tomorrow_weather": {
                "date": tomorrow_weather["date"],
                "condition": tomorrow_weather["overall_condition"],
                "icon": tomorrow_weather["overall_icon"],
                "good_hours": good_solar_hours
            },
            "recommendations": recommendations,
            "hourly_plan": energy_plan,
            "appliance_breakdown": consumption["appliances"],
            "summary": f"Your home uses {daily_kwh} kWh/day. Tomorrow: {tomorrow_weather['recommendation']}"
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Planning error: {str(e)}")



# =============================================================================
# NEW ENDPOINTS — PHASE 2 (Load Generation, Solar, Economics, GA, DQN)
# =============================================================================

# ─── Helper: build solar profile ─────────────────────────────────────────────
def _get_solar_profile(solar_kw: float, lat: float, lon: float,
                       year: int, num_hours: int) -> np.ndarray:
    """Try NASA POWER API; fall back to default SolarModel if offline."""
    try:
        nasa = SolarModelNASA(solar_kw, lat, lon, year=year)
        # Pick northern-hemisphere summer months (April onwards) for 30-day window
        start = 90 * 24   # hour ~April 1
        return nasa.get_profile(start_hour=start, num_hours=num_hours)
    except Exception:
        sm = SolarModel(solar_capacity_kw=solar_kw)
        return np.array([sm.get_generation(h) for h in range(num_hours)])


# ─── 1. Generate synthetic hourly load ───────────────────────────────────────
@app.post("/api/generate/load")
async def generate_synthetic_load(req: LoadGenRequest):
    """
    Generate a realistic hourly load profile from a user's monthly kWh.
    Uses K-Means cluster centroids + Markov transition matrix.
    """
    try:
        gen     = SyntheticLoadGenerator()
        profile = gen.generate(req.monthly_kwh, num_days=req.num_days, seed=req.seed)
        stats   = gen.get_stats(profile)
        daily   = profile.reshape(req.num_days, 24).tolist()
        return {
            "hourly_load"   : profile.tolist(),
            "daily_profiles": daily,
            "stats"         : stats,
            "monthly_kwh"   : req.monthly_kwh,
            "num_days"      : req.num_days,
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Load generation error: {e}")


# ─── 2. Get solar irradiance profile ─────────────────────────────────────────
@app.post("/api/solar/irradiance")
async def get_solar_profile(req: SolarRequest):
    """
    Return hourly solar generation profile (kWh) for a location.
    Fetches real irradiance from NASA POWER API (cached locally).
    """
    try:
        num_hours = 30 * 24
        profile   = _get_solar_profile(req.solar_kw, req.latitude,
                                        req.longitude, req.year, num_hours)
        daily = profile.reshape(30, 24).tolist()
        return {
            "hourly_solar"  : profile.tolist(),
            "daily_profiles": daily,
            "solar_kw"      : req.solar_kw,
            "latitude"      : req.latitude,
            "longitude"     : req.longitude,
            "total_kwh_30d" : round(float(profile.sum()), 2),
            "peak_kwh"      : round(float(profile.max()), 3),
            "daily_avg_kwh" : round(float(profile.mean() * 24), 2),
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Solar profile error: {e}")


# ─── 3. Calculate electricity bill ───────────────────────────────────────────
@app.post("/api/economics/bill")
async def calculate_bill(req: BillRequest):
    """
    Calculate monthly electricity bill using BESCOM Karnataka tiered tariff slabs.
    """
    try:
        bill = calculate_monthly_bill(req.monthly_kwh)
        return bill
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Bill calculation error: {e}")


# ─── 4. Compare Grid vs Solar scenarios ──────────────────────────────────────
@app.post("/api/economics/compare")
async def compare_energy_scenarios(req: ScenarioRequest):
    """
    Run a 30-day simulation and compare three scenarios:
      Grid-Only | Grid + Solar + Battery
    Returns monthly bills, savings, NPV, payback, CO₂ impact.
    """
    try:
        num_hours = req.num_days * 24

        # Generate load
        gen     = SyntheticLoadGenerator()
        load    = gen.generate(req.monthly_kwh, num_days=req.num_days, seed=42)

        # Solar profile
        solar = _get_solar_profile(req.solar_kw, req.latitude, req.longitude,
                                    req.year, num_hours)

        # Simulate energy flow
        from simulation_engine.battery_model import BatteryModel
        from simulation_engine.energy_flow   import EnergyFlow
        from simulation_engine.load_model    import LoadModel

        battery  = BatteryModel(
            capacity_kwh     = req.battery_kwh,
            max_charge_kw    = max(req.battery_kwh * 0.5, 0.1),
            max_discharge_kw = max(req.battery_kwh * 0.5, 0.1),
        )
        soc = battery.soc

        total_solar_used = 0.0
        total_grid       = 0.0

        for h in range(num_hours):
            ld = float(load[h])
            sl = float(solar[h])

            s2l = min(sl, ld)
            rem = ld - s2l
            exc = sl - s2l
            total_solar_used += s2l

            if exc > 0:
                battery.charge(exc)
            if rem > 0:
                dc = battery.discharge(rem)
                rem -= dc
                total_solar_used += dc
            total_grid += max(rem, 0)

        scale       = 8760 / num_hours
        annual_solar = total_solar_used * scale
        annual_grid  = total_grid       * scale

        result = compare_scenarios(
            monthly_kwh      = req.monthly_kwh,
            solar_kw         = req.solar_kw,
            battery_kwh      = req.battery_kwh,
            annual_solar_kwh = annual_solar,
            annual_grid_kwh  = annual_grid,
        )
        result["simulation"] = {
            "load_total_kwh" : round(float(load.sum()), 2),
            "solar_total_kwh": round(float(solar.sum()), 2),
            "grid_30d_kwh"   : round(float(total_grid), 2),
            "solar_used_30d" : round(float(total_solar_used), 2),
        }
        return result

    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Scenario comparison error: {e}")


# ─── 5. Genetic Algorithm system sizing ──────────────────────────────────────
@app.post("/api/optimize/size")
async def optimize_system_size(req: GARequest):
    """
    Run Genetic Algorithm to find optimal solar kW + battery kWh configuration
    that maximises NPV subject to the user's budget constraint.
    """
    try:
        num_hours = req.num_days * 24

        # Generate load
        gen  = SyntheticLoadGenerator()
        load = gen.generate(req.monthly_kwh, num_days=req.num_days, seed=42)

        # Solar irradiance (W/m²) — use max solar kW for irradiance extraction
        try:
            nasa  = SolarModelNASA(req.solar_max, req.latitude, req.longitude, year=req.year)
            irrad = nasa.irradiance_data[:num_hours]
        except Exception:
            sm    = SolarModel(solar_capacity_kw=1.0)
            irrad = np.array([sm.irradiance_profile[h % 24] * 1000
                              for h in range(num_hours)])

        ga = SystemSizingGA(
            load_profile    = load,
            solar_irradiance= irrad,
            monthly_kwh     = req.monthly_kwh,
            budget_inr      = req.budget_inr,
            population_size = req.population_size,
            generations     = req.generations,
            solar_range     = (req.solar_min, req.solar_max),
            battery_range   = (req.battery_min, req.battery_max),
            seed            = 42,
        )

        result = ga.run()
        return result

    except Exception as e:
        raise HTTPException(status_code=500, detail=f"GA optimization error: {e}")


# ─── 6. Train DQN dispatch agent ─────────────────────────────────────────────
@app.post("/api/dqn/train")
async def train_dqn_agent(req: DQNRequest):
    """
    Train DQN dispatch agent for the given system configuration.
    Returns training history and improvement metrics.
    Note: Episodes=50 takes ~10-30 seconds on CPU.
    """
    try:
        num_hours = req.num_days * 24

        # Load profile
        gen  = SyntheticLoadGenerator()
        load = gen.generate(req.monthly_kwh, num_days=req.num_days, seed=42)

        # Solar profile
        solar = _get_solar_profile(req.solar_kw, req.latitude, req.longitude,
                                    req.year, num_hours)

        # Train
        result = train_dqn(
            load_profile   = load,
            solar_profile  = solar,
            battery_kwh    = req.battery_kwh,
            tariff_per_kwh = req.tariff_per_kwh,
            episodes       = req.episodes,
            seed           = 42,
        )

        # Remove non-serialisable agent object
        result.pop("agent", None)

        # Add comparative load/solar stats
        result["load_stats"] = {
            "total_kwh" : round(float(load.sum()), 2),
            "peak_kw"   : round(float(load.max()), 3),
            "mean_kw"   : round(float(load.mean()), 3),
        }
        result["solar_stats"] = {
            "total_kwh" : round(float(solar.sum()), 2),
            "peak_kw"   : round(float(solar.max()), 3),
            "mean_kw"   : round(float(solar.mean()), 3),
        }
        return result

    except Exception as e:
        raise HTTPException(status_code=500, detail=f"DQN training error: {e}")


# ─── 7. Get saved DQN model status ───────────────────────────────────────────
@app.get("/api/dqn/status")
async def get_dqn_status():
    """Check if a trained DQN model exists and return its metadata."""
    root  = os.path.abspath(os.path.join(os.path.dirname(__file__), "../.."))
    path  = os.path.join(root, "results", "dqn_policy.json")
    if not os.path.exists(path):
        return {"exists": False, "message": "No trained model found. Run /api/dqn/train first."}
    try:
        with open(path) as fh:
            d = json.load(fh)
        return {
            "exists"        : True,
            "model_path"    : path,
            "epsilon"       : d.get("epsilon", None),
            "episodes_trained": len(d.get("ep_rewards", [])),
            "last_reward"   : d["ep_rewards"][-1] if d.get("ep_rewards") else None,
        }
    except Exception as e:
        return {"exists": True, "error": str(e)}


# ─── 8. Full economic report ──────────────────────────────────────────────────
@app.post("/api/report/full")
async def generate_full_report(req: ReportRequest):
    """
    Generate a complete A-Z economic report:
      Load generation → Solar profile → Scenario comparison → System cost → NPV
    """
    try:
        num_hours = req.num_days * 24

        # --- Load ---
        gen     = SyntheticLoadGenerator()
        load    = gen.generate(req.monthly_kwh, num_days=req.num_days, seed=42)
        load_stats = gen.get_stats(load)

        # --- Solar ---
        solar = _get_solar_profile(req.solar_kw, req.latitude, req.longitude,
                                    req.year, num_hours)

        # --- Simulate ---
        from simulation_engine.battery_model import BatteryModel
        battery = BatteryModel(
            capacity_kwh     = req.battery_kwh,
            max_charge_kw    = max(req.battery_kwh * 0.5, 0.1),
            max_discharge_kw = max(req.battery_kwh * 0.5, 0.1),
        )
        total_solar_used = 0.0
        total_grid       = 0.0
        soc_trace        = []

        for h in range(num_hours):
            ld = float(load[h]);  sl = float(solar[h])
            s2l = min(sl, ld);    rem = ld - s2l;  exc = sl - s2l
            total_solar_used += s2l
            if exc > 0: battery.charge(exc)
            if rem > 0:
                dc = battery.discharge(rem); rem -= dc; total_solar_used += dc
            total_grid += max(rem, 0)
            soc_trace.append(round(battery.get_soc_percent(), 1))

        scale        = 8760 / num_hours
        annual_solar = total_solar_used * scale
        annual_grid  = total_grid       * scale

        # --- Bill comparison ---
        grid_bill  = calculate_monthly_bill(req.monthly_kwh)
        solar_bill = calculate_monthly_bill(annual_grid / 12)

        # --- System cost & NPV ---
        sys_cost        = calculate_system_cost(req.solar_kw, req.battery_kwh)
        annual_savings  = (grid_bill["total_bill"] - solar_bill["total_bill"]) * 12
        npv_data        = calculate_npv(annual_savings, sys_cost["total_system_cost"],
                                        sys_cost["annual_maintenance"])
        payback         = calculate_payback(sys_cost["total_system_cost"],
                                            annual_savings, sys_cost["annual_maintenance"])
        self_suf        = min(100.0, annual_solar / (req.monthly_kwh * 12) * 100)
        grid_red        = min(100.0, (1 - annual_grid / (req.monthly_kwh * 12)) * 100)
        co2_saved       = round((req.monthly_kwh * 12 - annual_grid) * 0.82, 1)

        return {
            "report_generated_at"   : datetime.now().isoformat(),
            "user_inputs": {
                "monthly_kwh"       : req.monthly_kwh,
                "solar_kw"          : req.solar_kw,
                "battery_kwh"       : req.battery_kwh,
                "budget_inr"        : req.budget_inr,
                "location"          : {"lat": req.latitude, "lon": req.longitude},
            },
            "load_profile": {
                "stats"             : load_stats,
                "hourly_sample"     : load[:48].tolist(),   # first 2 days
            },
            "solar_profile": {
                "total_kwh_30d"     : round(float(solar.sum()), 2),
                "peak_kwh"          : round(float(solar.max()), 3),
                "hourly_sample"     : solar[:48].tolist(),
            },
            "simulation": {
                "soc_trace_sample"  : soc_trace[:48],
                "total_solar_used_30d": round(total_solar_used, 2),
                "total_grid_30d"    : round(total_grid, 2),
            },
            "grid_only_scenario": {
                "monthly_bill_inr"  : grid_bill["total_bill"],
                "annual_cost_inr"   : round(grid_bill["total_bill"] * 12, 2),
                "slab_breakdown"    : grid_bill["slab_breakdown"],
            },
            "solar_scenario": {
                "monthly_bill_inr"  : solar_bill["total_bill"],
                "annual_cost_inr"   : round(solar_bill["total_bill"] * 12, 2),
                "annual_savings_inr": round(annual_savings, 2),
                "monthly_savings_inr": round(annual_savings / 12, 2),
                "self_sufficiency_pct": round(self_suf, 1),
                "grid_reduction_pct": round(grid_red, 1),
                "co2_saved_kg_year" : co2_saved,
            },
            "system_economics": {
                **sys_cost,
                "npv_inr"           : npv_data["npv"],
                "irr_approx_pct"    : npv_data["irr_approx_pct"],
                "payback_years"     : payback if payback != float("inf") else None,
                "within_budget"     : sys_cost["total_system_cost"] <= req.budget_inr,
                "npv_cash_flow"     : npv_data["cumulative_cash_flow"],
            },
            "recommendation": _build_recommendation(payback, npv_data["npv"],
                                                     self_suf, annual_savings),
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Report generation error: {e}")


def _build_recommendation(payback, npv, self_suf, savings):
    if payback != float("inf") and payback < 5 and npv > 0:
        return {"badge": "HIGHLY RECOMMENDED ✅", "color": "#22c55e",
                "headline": f"Excellent — payback in {payback:.1f} yrs, NPV ₹{npv:,.0f}",
                "choice": "Solar + Battery"}
    elif payback != float("inf") and payback < 8 and npv > 0:
        return {"badge": "RECOMMENDED ✅", "color": "#14b8a6",
                "headline": f"Good investment — {payback:.1f}-yr payback, NPV ₹{npv:,.0f}",
                "choice": "Solar + Battery"}
    elif npv > 0:
        return {"badge": "WORTH CONSIDERING 🤔", "color": "#f59e0b",
                "headline": f"Positive NPV over 25 yrs (₹{npv:,.0f})",
                "choice": "Solar + Battery"}
    else:
        return {"badge": "REVIEW SYSTEM SIZE ⚠️", "color": "#f97316",
                "headline": "Reduce system size to improve economics",
                "choice": "Grid Only"}


# =============================================================================
# REAL-WORLD ENDPOINTS — Budget Advisory & 2-Day Weather
# =============================================================================

@app.post("/api/advisor/budget")
async def budget_advisor(req: BudgetRequest):
    """
    Given a budget in ₹ and monthly kWh, return:
    - Best-fit solar+battery package
    - What you get (components)
    - Estimated monthly savings and payback
    - All 5 packages with costs for comparison
    - Minimum budget required
    """
    try:
        # Best package for this budget
        result = get_package_for_budget(req.budget_inr)

        # Build all packages with economics for the user's consumption
        all_packages = []
        for pkg in BUDGET_PACKAGES:
            cost_data = calculate_system_cost(pkg["solar_kw"], pkg["battery_kwh"])
            net_cost  = cost_data["total_system_cost"] - pkg["subsidy_inr"]

            # Quick savings estimate (rough, no simulation)
            baseline_bill  = calculate_monthly_bill(req.monthly_kwh)
            # Assume solar covers a fraction proportional to solar_kw / (monthly_kwh/30/4)
            daily_kwh      = req.monthly_kwh / 30
            solar_daily    = pkg["solar_kw"] * 4.5   # ~4.5 peak sun hours India avg
            grid_daily     = max(0, daily_kwh - solar_daily)
            grid_monthly   = min(grid_daily * 30, req.monthly_kwh)
            solar_bill     = calculate_monthly_bill(grid_monthly)
            monthly_saving = baseline_bill["total_bill"] - solar_bill["total_bill"]
            annual_saving  = monthly_saving * 12
            maint          = cost_data["annual_maintenance"]
            payback        = calculate_payback(net_cost, annual_saving, maint)

            all_packages.append({
                **pkg,
                "system_cost_inr"    : round(net_cost, 0),
                "cost_before_subsidy": round(cost_data["total_system_cost"], 0),
                "subsidy_inr"        : pkg["subsidy_inr"],
                "monthly_savings_inr": round(monthly_saving, 0),
                "annual_savings_inr" : round(annual_saving, 0),
                "payback_years"      : payback if payback != float("inf") else None,
                "affordable"         : net_cost <= req.budget_inr,
                "grid_monthly_kwh"   : round(grid_monthly, 1),
                "solar_covers_pct"   : round(min(100, solar_daily / daily_kwh * 100), 1),
            })

        # If feasible, add economics to best package result
        if result["feasible"]:
            pkg     = result["package"]
            matched = next((p for p in all_packages if p["id"] == pkg["id"]), None)
            if matched:
                result["monthly_savings_inr"]  = matched["monthly_savings_inr"]
                result["annual_savings_inr"]   = matched["annual_savings_inr"]
                result["payback_years"]         = matched["payback_years"]
                result["solar_covers_pct"]      = matched["solar_covers_pct"]
                result["grid_monthly_kwh"]      = matched["grid_monthly_kwh"]

        return {
            "feasible"       : result["feasible"],
            "best_package"   : result,
            "all_packages"   : all_packages,
            "minimum_budget" : MINIMUM_BUDGET,
            "baseline_bill"  : calculate_monthly_bill(req.monthly_kwh),
            "input"          : {"monthly_kwh": req.monthly_kwh, "budget_inr": req.budget_inr},
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Budget advisor error: {e}")


@app.post("/api/weather/2day")
async def get_2day_weather(req: WeatherRequest):
    """
    Fetch real 48-hour weather forecast from Open-Meteo API.
    Returns today & tomorrow summary with:
    - Hourly cloud cover, rain probability, solar generation estimate
    - Human-readable advisory (e.g. charge battery warning)
    - Alert cards (danger/warning/success)
    """
    try:
        forecast = get_2day_advisory(req.latitude, req.longitude, req.solar_kw)
        return forecast
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Weather forecast error: {e}")


@app.get("/api/weather/2day")
async def get_2day_weather_get(
    lat: float = 12.97, lon: float = 77.59, solar_kw: float = 3.0
):
    """GET version of 2-day weather (for easy browser testing)."""
    try:
        return get_2day_advisory(lat, lon, solar_kw)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Weather forecast error: {e}")


@app.get("/api/packages")
async def get_all_packages():
    """Return all 5 budget packages with system costs (no economics calculation)."""
    packages = []
    for pkg in BUDGET_PACKAGES:
        cost = calculate_system_cost(pkg["solar_kw"], pkg["battery_kwh"])
        net  = cost["total_system_cost"] - pkg["subsidy_inr"]
        packages.append({
            **pkg,
            "system_cost_inr"    : round(net, 0),
            "cost_before_subsidy": round(cost["total_system_cost"], 0),
        })
    return {"packages": packages, "minimum_budget": MINIMUM_BUDGET}


# =============================================================================
if __name__ == "__main__":
    import uvicorn
    import sys, os
    # Add backend dir to path so uvicorn can find "main:app"
    sys.path.insert(0, os.path.dirname(__file__))
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=False)

