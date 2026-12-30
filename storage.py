"""Atomic private JSON writes shared by the independent workflow managers."""
import json
import time
import uuid
from pathlib import Path
from errors import BridgeError


def write_json(path, value):
    path=Path(path)
    temporary=path.with_name('.'+path.name+'.'+uuid.uuid4().hex+'.tmp')
    try:
        path.parent.mkdir(parents=True,exist_ok=True)
        temporary.write_text(json.dumps(value,ensure_ascii=False,indent=2),'utf-8')
        # Windows scanners/readers can briefly hold the destination without
        # delete sharing. Only retry our atomic file replacement, never an
        # external browser action. Each writer owns its own temporary file.
        for attempt in range(5):
            try:
                temporary.replace(path)
                break
            except PermissionError:
                if attempt==4:
                    raise
                time.sleep(.02*(attempt+1))
    except OSError as error:
        failure=BridgeError('STORAGE_WRITE_FAILED','本机记录写入失败；停止依赖持久化的动作，请检查磁盘空间与目录权限')
        failure.storage_detail={'file':path.name,'cause':str(error),'winerror':getattr(error,'winerror',None)}
        raise failure from error
    finally:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass
