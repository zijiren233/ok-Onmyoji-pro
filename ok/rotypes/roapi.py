from functools import lru_cache

from .inspectable import IInspectable, IActivationFactory
from .types import *
from .winstring import HSTRING

combase = windll.LoadLibrary('combase.dll')
RoGetActivationFactory = combase.RoGetActivationFactory
RoGetActivationFactory.argtypes = (HSTRING, REFGUID, POINTER(IInspectable))
RoGetActivationFactory.restype = check_hresult


class RO_INIT_TYPE(INT):
    RO_INIT_SINGLETHREADED = 0
    RO_INIT_MULTITHREADED = 1


RoInitialize = combase.RoInitialize
RoInitialize.argtypes = (RO_INIT_TYPE,)
RoInitialize.restype = check_hresult


@lru_cache()
def GetActivationFactory(classname, interface=IActivationFactory):
    insp = interface()
    RoGetActivationFactory(classname, interface.GUID, byref(insp))
    return insp


# MTA：同进程多实例会从各自线程调 WGC（自由线程帧池本就要求 MTA）；STA 会在
# 跨线程调用时炸套间。若宿主线程已被初始化成 STA（RPC_E_CHANGED_MODE）也不致命——
# WinRT API 在已初始化的套间上照常工作。
try:
    RoInitialize(RO_INIT_TYPE.RO_INIT_MULTITHREADED)
except OSError:
    pass
