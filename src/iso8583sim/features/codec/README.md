"""ISO 8583 neutral profile codec usage.

The codec handles a syntactic subset of ISO 8583:1987 (MTI 0200, 0210,
0400 and 0410), with ASCII fields and binary bitmaps. It does not implement
network headers, framing, semantic validation or transaction generation.
"""

from iso8583sim.features.codec import CodecError, Message, decode, encode

__all__ = ["CodecError", "Message", "decode", "encode"]
