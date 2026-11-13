"""Affiche les réglages du serveur SGLang qui tourne (modèle, précisions,
charge) : pour savoir sur quelle configuration une expérience a tourné.

Usage : `python exps/serveur_info.py [--url http://localhost:30000]`.
"""

import argparse
import json
import urllib.request

KEYS = ["model_path", "kv_cache_dtype", "mamba_ssm_dtype", "max_running_requests",
        "max_mamba_cache_size", "context_length", "enable_priority_scheduling"]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--url", default="http://localhost:30000")
    args = parser.parse_args()
    with urllib.request.urlopen(args.url + "/server_info", timeout=30) as response:
        info = json.loads(response.read())
    print(json.dumps({k: info.get(k) for k in KEYS}, indent=2))


if __name__ == "__main__":
    main()
