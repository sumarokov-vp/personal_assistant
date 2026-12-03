import importlib.util

collect_ignore_glob = [] if importlib.util.find_spec("tg_gateway") else ["*"]
