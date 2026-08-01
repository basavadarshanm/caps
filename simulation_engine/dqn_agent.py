"""
dqn_agent.py
============
Deep Q-Network (DQN) agent for intelligent energy dispatch control.

Pure-numpy implementation — no deep-learning framework required.

State  (6-dim)
--------------
  [load_norm, solar_norm, soc_norm, tariff_norm, sin(2πh/24), cos(2πh/24)]

Actions (3)
-----------
  0 = CHARGE    – force-charge battery from grid (surplus grid → battery)
  1 = DISCHARGE – priority discharge battery to meet load
  2 = AUTO      – optimal rule: solar → load → battery → grid

Reward
------
  (cost_without_agent − cost_with_agent) × scale − battery_stress_penalty

Training
--------
  Experience replay  (buffer size 10 000)
  Target network     (updated every `target_update_freq` episodes)
  ε-greedy decay     (1.0 → 0.05 over training)
  Adam optimiser     (implemented in numpy)

Usage
-----
>>> from simulation_engine.dqn_agent import train_dqn
>>> results = train_dqn(load_profile, solar_profile, battery_kwh=10.0, episodes=50)
>>> print(results["improvement_pct"])
"""

import numpy as np
import os
import json
from collections import deque


# ===========================================================================
# NEURAL NETWORK (3-layer fully connected, numpy Adam)
# ===========================================================================
class _NeuralNetwork:
    """
    3-layer fully-connected network: input → 64 → 64 → output
    Activations: ReLU (hidden), linear (output)
    Optimiser  : Adam
    """

    def __init__(self, input_dim: int, hidden: int, output_dim: int,
                 lr: float = 1e-3, seed: int = 42):
        rng = np.random.default_rng(seed)

        # He initialisation
        self.W1 = rng.normal(0, np.sqrt(2 / input_dim),  (hidden, input_dim))
        self.b1 = np.zeros((hidden, 1))
        self.W2 = rng.normal(0, np.sqrt(2 / hidden),     (hidden, hidden))
        self.b2 = np.zeros((hidden, 1))
        self.W3 = rng.normal(0, np.sqrt(2 / hidden),     (output_dim, hidden))
        self.b3 = np.zeros((output_dim, 1))

        # Adam state
        self.lr, self.b1a, self.b2a, self.eps = lr, 0.9, 0.999, 1e-8
        self.t  = 0
        self._m = {k: np.zeros_like(v) for k, v in self._params().items()}
        self._v = {k: np.zeros_like(v) for k, v in self._params().items()}

        # Forward-pass cache
        self._cache = {}

    # ------------------------------------------------------------------
    def _params(self) -> dict:
        return {"W1": self.W1, "b1": self.b1,
                "W2": self.W2, "b2": self.b2,
                "W3": self.W3, "b3": self.b3}

    # ------------------------------------------------------------------
    def forward(self, x: np.ndarray) -> np.ndarray:
        """
        x: (input_dim,) or (batch, input_dim)
        Returns: (batch, output_dim)
        """
        if x.ndim == 1:
            x = x.reshape(-1, 1)        # (input, 1)
        else:
            x = x.T                     # (input, batch)

        z1 = self.W1 @ x + self.b1
        a1 = np.maximum(0.0, z1)
        z2 = self.W2 @ a1 + self.b2
        a2 = np.maximum(0.0, z2)
        z3 = self.W3 @ a2 + self.b3

        self._cache = {"x": x, "z1": z1, "a1": a1, "z2": z2, "a2": a2}
        return z3.T                     # (batch, output)

    # ------------------------------------------------------------------
    def backward(self, states: np.ndarray, targets: np.ndarray,
                 actions: np.ndarray) -> float:
        """
        MSE loss only on the Q-value of the taken action.
        states  : (batch, input_dim)
        targets : (batch,)
        actions : (batch,) int
        Returns : scalar loss
        """
        batch  = states.shape[0]
        q_pred = self.forward(states)                        # (batch, n_act)
        q_taken = q_pred[np.arange(batch), actions]
        loss    = float(np.mean((q_taken - targets) ** 2))

        # Gradient through taken actions only
        dq      = np.zeros_like(q_pred)
        dq[np.arange(batch), actions] = 2 * (q_taken - targets) / batch

        x, z1, a1, z2, a2 = (self._cache[k]
                              for k in ("x", "z1", "a1", "z2", "a2"))

        dz3 = dq.T
        dW3 = dz3 @ a2.T
        db3 = dz3.sum(1, keepdims=True)

        da2 = self.W3.T @ dz3
        dz2 = da2 * (z2 > 0)
        dW2 = dz2 @ a1.T
        db2 = dz2.sum(1, keepdims=True)

        da1 = self.W2.T @ dz2
        dz1 = da1 * (z1 > 0)
        dW1 = dz1 @ x.T
        db1 = dz1.sum(1, keepdims=True)

        grads = {"W1": dW1, "b1": db1, "W2": dW2, "b2": db2,
                 "W3": dW3, "b3": db3}
        self._adam_step(grads)
        return loss

    # ------------------------------------------------------------------
    def _adam_step(self, grads: dict):
        self.t += 1
        for k, g in grads.items():
            self._m[k] = self.b1a * self._m[k] + (1 - self.b1a) * g
            self._v[k] = self.b2a * self._v[k] + (1 - self.b2a) * g ** 2
            mh = self._m[k] / (1 - self.b1a ** self.t)
            vh = self._v[k] / (1 - self.b2a ** self.t)
            p  = getattr(self, k) - self.lr * mh / (np.sqrt(vh) + self.eps)
            setattr(self, k, p)
        # Refresh _params cache for copy_from
        self._m = {k: self._m[k] for k in self._params()}
        self._v = {k: self._v[k] for k in self._params()}

    # ------------------------------------------------------------------
    def copy_from(self, other: "_NeuralNetwork"):
        for k in self._params():
            setattr(self, k, getattr(other, k).copy())

    def to_dict(self) -> dict:
        return {k: v.tolist() for k, v in self._params().items()}

    def from_dict(self, d: dict):
        for k, v in d.items():
            setattr(self, k, np.array(v, dtype=float))


# ===========================================================================
# ENERGY ENVIRONMENT
# ===========================================================================
class EnergyEnv:
    """
    Hour-step energy dispatch environment for DQN training.

    One episode = len(load_profile) hours (e.g. 720 h for 30 days).
    """

    ACTION_NAMES = {0: "CHARGE", 1: "DISCHARGE", 2: "AUTO"}

    def __init__(self, load_profile, solar_profile, battery_kwh: float,
                 tariff_per_kwh: float = 6.50):
        self.load       = np.array(load_profile,  dtype=float)
        self.solar      = np.array(solar_profile, dtype=float)
        self.batt_cap   = float(battery_kwh)
        self.tariff     = float(tariff_per_kwh)
        self.T          = len(self.load)

        # Normalisation
        self._lmax  = max(self.load.max(),  1e-6)
        self._smax  = max(self.solar.max(), 1e-6)

        self.reset()

    # ------------------------------------------------------------------
    def reset(self) -> np.ndarray:
        self.t             = 0
        self.soc           = self.batt_cap * 0.50
        self.total_grid    = 0.0
        self.total_savings = 0.0
        return self._state()

    # ------------------------------------------------------------------
    def _state(self) -> np.ndarray:
        t    = self.t % self.T
        h    = t % 24
        soc_p = self.soc / max(self.batt_cap, 1e-6)
        return np.array([
            self.load[t]  / self._lmax,
            self.solar[t] / self._smax,
            soc_p,
            self.tariff   / 10.0,
            np.sin(2 * np.pi * h / 24),
            np.cos(2 * np.pi * h / 24),
        ], dtype=np.float32)

    # ------------------------------------------------------------------
    def step(self, action: int):
        t     = self.t % self.T
        load  = self.load[t]
        solar = self.solar[t]

        soc_min  = self.batt_cap * 0.20
        soc_max  = self.batt_cap
        max_rate = max(self.batt_cap * 0.50, 0.1)
        ch_eff   = 0.95
        dc_eff   = 0.95
        stress   = 0.0

        if action == 0:            # CHARGE (grid → battery)
            s2l  = min(solar, load)
            rem  = load - s2l
            can_ch = min(max_rate, (soc_max - self.soc) / ch_eff)
            charged = can_ch * ch_eff
            self.soc += charged
            grid_used = rem + can_ch   # load residual + charging draw

        elif action == 1:          # DISCHARGE (battery → load)
            s2l  = min(solar, load)
            rem  = load - s2l
            can_dc = min(max_rate, (self.soc - soc_min) / dc_eff)
            can_dc = max(can_dc, 0)
            dc     = min(rem / dc_eff, can_dc)
            self.soc -= dc
            rem   -= dc * dc_eff
            grid_used = max(rem, 0)
            stress = 0.02 * dc

        else:                      # AUTO — solar → battery → grid
            s2l  = min(solar, load)
            rem  = load - s2l
            excess = solar - s2l

            if excess > 0 and self.soc < soc_max:
                can_ch = min(max_rate, (soc_max - self.soc) / ch_eff)
                self.soc += min(excess, can_ch) * ch_eff

            if rem > 0 and self.soc > soc_min:
                can_dc = min(max_rate, (self.soc - soc_min) / dc_eff)
                dc     = min(rem / dc_eff, can_dc)
                dc     = max(dc, 0)
                self.soc -= dc
                rem  -= dc * dc_eff

            grid_used = max(rem, 0)

        self.soc = np.clip(self.soc, 0.0, soc_max)

        # Reward: savings vs all-grid baseline, minus stress
        baseline_cost = load      * self.tariff / 1000.0
        actual_cost   = grid_used * self.tariff / 1000.0 + stress
        reward        = (baseline_cost - actual_cost) * 10.0

        self.total_grid    += grid_used
        self.total_savings += (baseline_cost - actual_cost)

        self.t += 1
        done   = (self.t >= self.T)
        next_s = self._state() if not done else np.zeros(6, dtype=np.float32)
        return next_s, float(reward), done, {"grid_used": grid_used}


# ===========================================================================
# DQN AGENT
# ===========================================================================
class DQNAgent:
    """DQN agent with experience replay and target network."""

    STATE_DIM = 6
    N_ACTIONS = 3

    def __init__(
        self,
        hidden_dim          : int   = 64,
        lr                  : float = 1e-3,
        gamma               : float = 0.95,
        epsilon_start       : float = 1.0,
        epsilon_end         : float = 0.05,
        epsilon_decay       : float = 0.995,
        buffer_size         : int   = 10_000,
        batch_size          : int   = 64,
        target_update_freq  : int   = 10,
        seed                : int   = 42,
    ):
        self.gamma       = gamma
        self.epsilon     = epsilon_start
        self.eps_end     = epsilon_end
        self.eps_decay   = epsilon_decay
        self.batch_size  = batch_size
        self.tgt_freq    = target_update_freq
        self.rng         = np.random.default_rng(seed)

        self.q_net  = _NeuralNetwork(self.STATE_DIM, hidden_dim, self.N_ACTIONS,
                                     lr=lr, seed=seed)
        self.tgt_net = _NeuralNetwork(self.STATE_DIM, hidden_dim, self.N_ACTIONS,
                                      lr=lr, seed=seed + 1)
        self.tgt_net.copy_from(self.q_net)

        self.buffer  = deque(maxlen=buffer_size)
        self.ep_rewards: list = []
        self.ep_grids  : list = []

    # ------------------------------------------------------------------
    def act(self, state: np.ndarray) -> int:
        if self.rng.random() < self.epsilon:
            return int(self.rng.integers(self.N_ACTIONS))
        q = self.q_net.forward(state)   # (1, n_act)
        return int(np.argmax(q))

    def store(self, s, a, r, ns, done):
        self.buffer.append((s, int(a), float(r), ns, float(done)))

    def learn(self) -> float:
        if len(self.buffer) < self.batch_size:
            return 0.0
        idx   = self.rng.choice(len(self.buffer), self.batch_size, replace=False)
        batch = [self.buffer[i] for i in idx]

        states  = np.array([b[0] for b in batch], dtype=np.float32)
        actions = np.array([b[1] for b in batch], dtype=np.int32)
        rewards = np.array([b[2] for b in batch], dtype=np.float64)
        nstates = np.array([b[3] for b in batch], dtype=np.float32)
        dones   = np.array([b[4] for b in batch], dtype=np.float64)

        q_next  = self.tgt_net.forward(nstates)          # (batch, n_act)
        targets = rewards + self.gamma * np.max(q_next, axis=1) * (1 - dones)

        loss = self.q_net.backward(states, targets, actions)
        self.epsilon = max(self.eps_end, self.epsilon * self.eps_decay)
        return loss

    def update_target(self):
        self.tgt_net.copy_from(self.q_net)

    # ------------------------------------------------------------------
    def save(self, path: str):
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        with open(path, "w") as fh:
            json.dump({
                "q_net"        : self.q_net.to_dict(),
                "epsilon"      : self.epsilon,
                "ep_rewards"   : self.ep_rewards,
                "ep_grids"     : self.ep_grids,
            }, fh)

    def load(self, path: str):
        with open(path) as fh:
            d = json.load(fh)
        self.q_net.from_dict(d["q_net"])
        self.tgt_net.copy_from(self.q_net)
        self.epsilon    = d.get("epsilon",    self.eps_end)
        self.ep_rewards = d.get("ep_rewards", [])
        self.ep_grids   = d.get("ep_grids",   [])


# ===========================================================================
# TRAIN FUNCTION
# ===========================================================================
def train_dqn(
    load_profile    ,
    solar_profile   ,
    battery_kwh     : float = 10.0,
    tariff_per_kwh  : float = 6.50,
    episodes        : int   = 50,
    seed            : int   = 42,
    progress_callback       = None,
) -> dict:
    """
    Train the DQN agent on the given profiles.

    Parameters
    ----------
    load_profile      : array-like – hourly load (kWh)
    solar_profile     : array-like – hourly solar generation (kWh)
    battery_kwh       : float      – battery capacity
    tariff_per_kwh    : float      – grid tariff (₹/kWh)
    episodes          : int        – training episodes
    seed              : int        – random seed
    progress_callback : callable(episode, total_reward, grid_kwh, epsilon)

    Returns
    -------
    dict with training_history, improvement_pct, model_path, etc.
    """
    env   = EnergyEnv(load_profile, solar_profile, battery_kwh, tariff_per_kwh)
    agent = DQNAgent(seed=seed)
    history = []

    for ep in range(episodes):
        state      = env.reset()
        ep_reward  = 0.0
        ep_loss    = 0.0
        ep_steps   = 0

        while True:
            action             = agent.act(state)
            next_s, r, done, _ = env.step(action)
            agent.store(state, action, r, next_s, done)
            ep_loss  += agent.learn()
            ep_reward += r
            ep_steps  += 1
            state      = next_s
            if done:
                break

        if ep % agent.tgt_freq == 0:
            agent.update_target()

        agent.ep_rewards.append(ep_reward)
        agent.ep_grids.append(env.total_grid)

        entry = {
            "episode"          : ep,
            "total_reward"     : round(ep_reward,  3),
            "total_grid_kwh"   : round(env.total_grid, 3),
            "total_savings_inr": round(env.total_savings, 3),
            "epsilon"          : round(agent.epsilon, 4),
            "avg_loss"         : round(ep_loss / max(ep_steps, 1), 6),
        }
        history.append(entry)

        if progress_callback:
            progress_callback(ep, ep_reward, env.total_grid, agent.epsilon)

    # Save model
    root       = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
    model_path = os.path.join(root, "results", "dqn_policy.json")
    os.makedirs(os.path.dirname(model_path), exist_ok=True)
    agent.save(model_path)

    # Improvement metric
    n       = max(episodes // 5, 1)
    first_g = np.mean([h["total_grid_kwh"] for h in history[:n]])
    last_g  = np.mean([h["total_grid_kwh"] for h in history[-n:]])
    impr    = (first_g - last_g) / max(first_g, 1e-6) * 100.0

    return {
        "episodes"          : episodes,
        "training_history"  : history,
        "improvement_pct"   : round(impr, 2),
        "baseline_grid_kwh" : round(first_g, 2),
        "final_grid_kwh"    : round(last_g,  2),
        "model_path"        : model_path,
        "agent"             : agent,
    }


# ===========================================================================
# SELF-TEST
# ===========================================================================
if __name__ == "__main__":
    import sys, os
    sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

    from simulation_engine.solar_model import SolarModel
    np.random.seed(0)
    T     = 168
    load  = np.random.uniform(0.5, 2.5, T)
    sm    = SolarModel(solar_capacity_kw=5)
    solar = np.array([sm.get_generation(h) for h in range(T)])

    print("DQN smoke test (5 episodes)…")
    res = train_dqn(load, solar, battery_kwh=10.0, episodes=5, seed=42)
    print(f"Improvement : {res['improvement_pct']} %")
    print(f"Final grid  : {res['final_grid_kwh']} kWh")
    print(f"Model saved : {res['model_path']}")
