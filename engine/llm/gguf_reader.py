"""Small GGUF parser for tensor metadata and explicitly supported public quant types."""

import struct


GGUF_TYPES = {
    0: 'FLOAT32', 1: 'FLOAT16', 2: 'Q4_0', 3: 'Q4_1', 6: 'Q5_0', 7: 'Q5_1',
    8: 'Q8_0', 9: 'Q8_1', 10: 'Q2_K', 11: 'Q3_K', 12: 'Q4_K', 13: 'Q5_K',
    14: 'Q6_K', 15: 'Q8_K',
}


class UnsupportedGGUFQuant(RuntimeError):
    pass


def read_header(path):
    with open(path, 'rb') as f:
        header = f.read(4)
        if header != b'GGUF':
            raise ValueError('Not a GGUF file.')
        version, tensor_count, kv_count = struct.unpack('<III', f.read(12))
        return {'magic': header.decode('ascii'), 'version': version,
                'tensor_count': tensor_count, 'kv_count': kv_count,
                'metadata': {}, 'tensors': []}
