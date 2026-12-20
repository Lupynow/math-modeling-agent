"""Example draft for an offline review. Imported as text, never executed here."""

# Unlike the generic planner, the offline example contains no model inference.
DRAFT = """import json, sys
import numpy as np
from scipy.optimize import Bounds, LinearConstraint, milp

data = json.load(sys.stdin)
pipes = data["pipes"]
n = len(pipes)
names = sorted({e[key] for e in pipes for key in ("start","end")})
A = np.zeros((len(names), 2*n))
b = np.zeros(len(names))
for j, e in enumerate(pipes):
    A[names.index(e["start"]),j] = 1
    A[names.index(e["end"]),j] = -1
b[names.index(data["source"])] = data["demand"]
b[names.index(data["sink"])] = -data["demand"]
cap = np.array([e["capacity"] for e in pipes])
cost = [e["cost"] for e in pipes] + [e["fixed"] for e in pipes]
result = milp(cost, integrality=[0]*n+[1]*n,
              bounds=Bounds(np.zeros(2*n), np.r_[cap,np.ones(n)]),
              constraints=[LinearConstraint(A,b,b),
                  LinearConstraint(np.c_[np.eye(n),-np.diag(cap)],-np.inf,0)],
              options={"time_limit": 12})
if not result.success:
    raise ValueError("No verified solution")
print(json.dumps({"flow":result.x[:n].tolist(), "cost":float(result.fun)}))
"""
