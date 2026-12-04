"""Import the safety/orchestration code without loading host disk handlers."""
import importlib.util
from pathlib import Path
import sys
import types

BACKEND = Path(__file__).resolve().parents[1] / 'install.py'


def load_backend():
    modules = {
        'archinstall.lib.disk.device_handler': ('device_handler',),
        'archinstall.lib.disk.filesystem': ('FilesystemHandler',),
        'archinstall.lib.installer': ('Installer',),
        'archinstall.lib.mirror.mirror_handler': ('MirrorListHandler',),
        'archinstall.lib.models.device': (
            'DeviceModification', 'DiskEncryption', 'DiskLayoutConfiguration',
            'DiskLayoutType', 'EncryptionType', 'FilesystemType',
            'ModificationStatus', 'PartitionFlag', 'PartitionModification',
            'PartitionType', 'Size', 'Unit'),
        'archinstall.lib.models.mirrors': (
            'CustomRepository', 'MirrorConfiguration', 'SignCheck', 'SignOption'),
        'archinstall.lib.models.users': ('Password', 'User'),
        'archinstall.lib.models.bootloader': ('Bootloader',),
        'archinstall.lib.models.locale': ('LocaleConfiguration',),
    }
    for name, attributes in modules.items():
        pieces = name.split('.')
        for end in range(1, len(pieces) + 1):
            module_name = '.'.join(pieces[:end])
            sys.modules.setdefault(module_name, types.ModuleType(module_name))
        for attribute in attributes:
            setattr(sys.modules[name], attribute, type(attribute, (), {}))
    sys.modules['archinstall.lib.models.locale'].LocaleConfiguration = types.SimpleNamespace
    spec = importlib.util.spec_from_file_location('orinos_backend', BACKEND)
    backend = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(backend)
    backend.load_installation_library()
    return backend
