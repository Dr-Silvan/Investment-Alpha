"""Content-based identity: changing stage code needs no manual version bump."""
from pathlib import Path
from importlib import import_module
from .core import digest

MODULES=('decision_support.core','decision_support.adapter','decision_support.analyzer',
         'decision_support.overlay','decision_support.performance','engine','signals',
         'discount_signals','supplemental','laser_signals','harmonic_signals','harmonics')

def manifest(config):
    modules={name:Path(import_module(name).__file__).read_text() for name in MODULES}
    hashes={name:digest(text) for name,text in modules.items()}
    return dict(id=digest([config.fingerprint,hashes]),config_hash=config.fingerprint,modules=hashes)
