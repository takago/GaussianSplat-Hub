from dataclasses import dataclass
from pathlib import Path
import os
@dataclass(frozen=True)
class Config:
    root:Path
    api_key:str
    signing:bool=True
    max_upload:int=272*1024**2
    conversion_timeout:int=180
    public_read:bool=False
    worker_token:str=""
    enable_mock:bool=False
    job_lease_seconds:int=90
    job_timeout_seconds:int=1800
    enable_unisharp:bool=False
    @classmethod
    def env(cls):
        key=os.environ.get('GS_API_KEY','')
        if len(key)<24:raise RuntimeError('Set GS_API_KEY (at least 24 characters) before starting')
        return cls(Path(os.environ.get('GS_DATA_DIR','data')).resolve(),key,os.environ.get('GS_SIGNING','1')!='0',public_read=os.environ.get('GS_PUBLIC_READ','0')=='1',
            worker_token=os.environ.get('GS_WORKER_TOKEN',''),enable_mock=os.environ.get('GS_ENABLE_MOCK','0')=='1',enable_unisharp=os.environ.get('GS_ENABLE_UNISHARP','0')=='1')
