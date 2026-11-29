# Stage7.1D.2 is offline-only. Remove inherited secrets without reading their values.
import os
for _name in list(os.environ):
 if _name.endswith('API_KEY'):os.environ.pop(_name,None)
os.environ['DEEPSEEK_ENABLED']='false'
os.environ['AGENT_ENABLED']='false'
"""Static approved knowledge only; no business lookup tools."""
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[3]
WORKSPACE=Path(__file__).resolve().parents[1]
OUTPUT=ROOT/'outputs/live_owner_test_v1'
DEPENDENCIES=OUTPUT/'dependencies'
if str(DEPENDENCIES) not in sys.path:sys.path.append(str(DEPENDENCIES))
VERSION='rag-7.1b-v1'
