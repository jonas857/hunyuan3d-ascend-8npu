import os
from torch.utils.cpp_extension import load

os.environ.setdefault('MAX_JOBS', '16')
extension = load(
    name='rasterize_image',
    sources=['./hy3dgen/texgen/custom_rasterizer/rasterizer.cpp'],
    verbose=True,
)
print('RASTERIZER_EXTENSION=' + str(extension))
