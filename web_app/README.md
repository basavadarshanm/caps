# 🌐 AI-Powered Energy Grid Management Web Application

## Overview
A modern web-based dashboard for monitoring and managing renewable energy grids with AI-powered insights, real-time simulation, and interactive visualizations.

## Features

### 📊 Real-time Monitoring
- Live system status updates
- Energy flow visualization
- Battery state of charge tracking
- Grid dependency metrics

### 🎛️ Interactive Simulation
- Customize solar capacity, battery size, and power ratings
- Run simulations with different parameters
- View detailed energy balance analytics
- Compare scenarios

### 📈 Data Visualization
- Interactive charts using Chart.js
- Energy flow analysis
- Load profile visualization
- Battery performance tracking
- Energy distribution pie charts

### 🤖 AI Insights (Ready for ML Integration)
- Load prediction framework
- Optimization recommendations
- System health monitoring
- Anomaly detection hooks

## Architecture

```
web_app/
├── backend/
│   └── main.py          # FastAPI server with REST API
└── frontend/
    ├── index.html       # Main dashboard
    ├── css/
    │   └── style.css    # Styling
    └── js/
        └── app.js       # Charts & interactivity
```

## API Endpoints

### Data Endpoints
- `GET /api/data/load` - Get historical load data
- `GET /api/data/simulation` - Get simulation results
- `GET /api/stats/summary` - Get summary statistics
- `GET /api/analytics/energy_balance` - Get energy balance data

### Simulation
- `POST /api/simulation/run` - Run new simulation with custom parameters

### AI & Predictions
- `GET /api/predictions/load` - Get load predictions (ML ready)

### System Status
- `GET /api/system/status` - Get real-time system status
- `GET /api/health` - Health check

## Installation

1. **Install dependencies:**
   ```bash
   pip install -r requirements.txt
   ```

2. **Run the server:**
   ```bash
   cd web_app/backend
   python main.py
   ```

   Or use uvicorn directly:
   ```bash
   uvicorn web_app.backend.main:app --reload --host 0.0.0.0 --port 8000
   ```

3. **Access the dashboard:**
   Open your browser and navigate to:
   ```
   http://localhost:8000
   ```

## Quick Start

### Option 1: Using Python
```bash
# From project root
cd web_app/backend
python main.py
```

### Option 2: Using PowerShell script
```powershell
# From project root
.\run_webapp.ps1
```

### Option 3: Using uvicorn
```bash
# From project root
uvicorn web_app.backend.main:app --reload --port 8000
```

## Usage

1. **View Dashboard**: Navigate to `http://localhost:8000`
2. **Monitor System**: Real-time stats update automatically
3. **Run Simulation**: 
   - Adjust parameters in the control panel
   - Click "Run Simulation"
   - View updated results in charts
4. **Get Predictions**: Click "Get Forecast" in AI Insights section

## Customization

### Modify Simulation Parameters
Edit values in the simulation form:
- Solar Capacity (kW)
- Battery Capacity (kWh)
- Charge/Discharge Power (kW)
- Simulation Duration (hours)

### Add ML Models
The application has hooks for AI integration:
- `/api/predictions/load` - Replace with LSTM/GRU model
- Add new prediction endpoints in `backend/main.py`
- Integrate TensorFlow/PyTorch models

### Extend Visualizations
- Add new charts in `frontend/index.html`
- Create chart functions in `frontend/js/app.js`
- Style with `frontend/css/style.css`

## Technology Stack

**Backend:**
- FastAPI (Modern Python web framework)
- Pandas (Data processing)
- NumPy (Numerical computing)

**Frontend:**
- HTML5/CSS3
- Vanilla JavaScript
- Chart.js (Interactive charts)

**Simulation Engine:**
- Custom Python modules from `simulation_engine/`
- Synthetic load generation from `synthetic_load/`

## Future Enhancements

- [ ] WebSocket for real-time updates
- [ ] LSTM/GRU load forecasting models
- [ ] Reinforcement learning for optimal control
- [ ] Multi-node grid topology
- [ ] Weather API integration
- [ ] User authentication
- [ ] Database integration (PostgreSQL/InfluxDB)
- [ ] Export reports (PDF/Excel)
- [ ] Mobile responsive improvements
- [ ] Dark mode toggle

## Troubleshooting

**Port already in use:**
```bash
# Use a different port
uvicorn web_app.backend.main:app --port 8001
```

**Module not found errors:**
Ensure you're running from the project root and all dependencies are installed.

**No data displayed:**
- Check that `outputs/cleaned_hourly.csv` exists
- Check that `results/simulation_outputs.csv` exists
- Run a simulation first

## License
Academic use for Capstone Project

## Support
For issues or questions, check the main project README or contact the development team.
