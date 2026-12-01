"""Isola arquivos de runtime durante os testes.

Importar este módulo antes de painel/price_guardian garante que os testes
nunca gravem no anomalias_detectadas.json real do projeto.
"""
import os
import tempfile

_folder = tempfile.mkdtemp(prefix="buscabusca-tests-")
os.environ.setdefault("BUSCABUSCA_ANOMALY_LOG_FILE", os.path.join(_folder, "anomalias_detectadas.json"))
os.environ.setdefault("BUSCABUSCA_CATEGORY_LEARNING_FILE", os.path.join(_folder, "aprendizado_categorias.json"))
