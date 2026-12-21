import math


def validate(vector, dim):
    if (not vector or len(vector) != dim or not all(math.isfinite(v) for v in vector)
            or not any(vector)):
        raise ValueError("Embedding inválido")
    return vector
