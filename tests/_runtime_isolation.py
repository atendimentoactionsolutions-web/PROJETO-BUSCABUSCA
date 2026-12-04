"""Isola arquivos de runtime durante os testes.

Importar este módulo antes de painel/price_guardian garante que os testes
nunca gravem no anomalias_detectadas.json real do projeto.
"""
import os
import tempfile

_folder = tempfile.mkdtemp(prefix="buscabusca-tests-")
os.environ.setdefault("BUSCABUSCA_ANOMALY_LOG_FILE", os.path.join(_folder, "anomalias_detectadas.json"))
os.environ.setdefault("BUSCABUSCA_CATEGORY_LEARNING_FILE", os.path.join(_folder, "aprendizado_categorias.json"))
os.environ.setdefault("BUSCABUSCA_APPLE_LAUNCHES_FILE", os.path.join(_folder, "lancamentos_apple.json"))
os.environ.setdefault("BUSCABUSCA_APPLE_LAUNCH_AUDIT_FILE", os.path.join(_folder, "ultima_auditoria_lancamentos.json"))
os.environ.setdefault("BUSCABUSCA_COLOR_CACHE_FILE", os.path.join(_folder, "apple_colors_cache.json"))
os.environ.setdefault("BUSCABUSCA_AI_DIR", _folder)
os.environ["BUSCABUSCA_AI_LINE_READER"] = "0"
