"""PSKatana asset pipeline.

Converts source art and geometry into the packed binary formats the PS1
runtime loads from disc. See docs/ASSET_PIPELINE.md for the contract.

Formats (all little endian, all interned into a .pka archive):

  .tim        standard PlayStation TIM, 4-bit with a 16 entry CLUT
  .gmd        GTE ready triangle mesh with per face colour and per corner UV
  .col        quantised collision triangle soup with a uniform grid
  .pka        archive: magic 'PKA1', count, then (name, offset, size) entries
"""

from . import collision, level, mesh, pack, tim  # noqa: F401

__all__ = ["collision", "level", "mesh", "pack", "tim"]
