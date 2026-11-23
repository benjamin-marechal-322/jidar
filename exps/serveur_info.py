"""Affiche les réglages du serveur SGLang qui tourne (modèle, précisions,
charge) : pour savoir sur quelle configuration une expérience a tourné.

Usage : `python exps/serveur_info.py [--url http://localhost:30000]`.
"""

import argparse
import json
import urllib.request

KEYS = ["model_path", "kv_cache_dtype", "mamba_ssm_dtype", "max_running_requests",
        "max_mamba_cache_size", "context_length", "enable_priority_scheduling", "version",
        "attention_backend", "prefill_attention_backend", "decode_attention_backend",
        "moe_runner_backend", "disable_cuda_graph", "cuda_graph_max_bs",
        "swa_full_tokens_ratio", "max_total_num_tokens", "mem_fraction_static", "quantization"]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--url", default="http://localhost:30000")
    parser.add_argument("--tout", action="store_true", help="tous les réglages, en plus")
    args = parser.parse_args()
    with urllib.request.urlopen(args.url + "/server_info", timeout=30) as response:
        info = json.loads(response.read())
    print(json.dumps({k: info.get(k) for k in KEYS}, indent=2))
    # Les réserves du cache (dont celle des fenêtres glissantes) sont dans l'état interne.
    for state in info.get("internal_states") or []:
        if "memory_usage" in state:
            print(json.dumps(state["memory_usage"], indent=2))
    if args.tout:
        print(json.dumps(info, indent=2, default=str)[:20000])


if __name__ == "__main__":
    main()
