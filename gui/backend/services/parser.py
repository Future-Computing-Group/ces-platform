import re
from typing import Optional, Dict, Any

def parse_simulation_line(line: str) -> Optional[Dict[str, Any]]:
    """
    Parse a real-time stdout line from CES and extract useful metrics.
    For example, looking for strings like 'Episode 100 Reward: -450.2'
    to stream live profit charts to the frontend.
    """
    
    # Placeholder Regex for DDPG reward
    # Example matching: "Episode: 50 | Total Reward: 125.4"
    reward_match = re.search(r"Episode:\s*(\d+).*?Total Reward:\s*([-\d.]+)", line)
    if reward_match:
        return {
            "type": "reward",
            "episode": int(reward_match.group(1)),
            "reward": float(reward_match.group(2))
        }
    
    # Placeholder for Task Success Rate
    # Example matching: "Task Success Rate: 0.98"
    success_match = re.search(r"Task Success Rate:\s*([0-9.]+)", line)
    if success_match:
        return {
            "type": "success_rate",
            "value": float(success_match.group(1))
        }
        
    return None
