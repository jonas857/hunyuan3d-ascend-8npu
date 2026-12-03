import json
import os
import torch
import torch_npu
import torchair

info = {
    'torch': torch.__version__,
    'torch_npu': torch_npu.__version__,
    'torchair': getattr(torchair, '__version__', 'unknown'),
    'npu_available': torch.npu.is_available(),
    'npu_count_visible': torch.npu.device_count(),
    'ascend_rt_visible_devices': os.environ.get('ASCEND_RT_VISIBLE_DEVICES', ''),
}
print('NPU_VERIFY=' + json.dumps(info))
assert info['npu_available']
assert info['npu_count_visible'] >= 1
x = torch.ones((1024, 1024), dtype=torch.float32, device='npu:0')
y = (x @ x).sum().item()
print('NPU_MATMUL_OK=' + str(y))
