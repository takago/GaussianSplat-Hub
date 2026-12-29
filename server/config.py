from dataclasses import dataclass, field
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
    enable_mock:bool=False
    job_timeout_seconds:int=1800
    mcp_enabled:bool=False
    mcp_http_key:str=field(default="",repr=False)
    mcp_enable_generation:bool=False
    @classmethod
    def env(cls):
        key=os.environ.get('GS_API_KEY','')
        if len(key)<24:raise RuntimeError('Set GS_API_KEY (at least 24 characters) before starting')
        return cls(Path(os.environ.get('GS_DATA_DIR','data')).resolve(),key,os.environ.get('GS_SIGNING','1')!='0',public_read=os.environ.get('GS_PUBLIC_READ','0')=='1',
            enable_mock=os.environ.get('GS_ENABLE_MOCK','0')=='1',
            mcp_enabled=os.environ.get('GS_MCP_ENABLED','0')=='1',mcp_http_key=os.environ.get('GS_MCP_HTTP_KEY',''),
            mcp_enable_generation=os.environ.get('GS_MCP_ENABLE_GENERATION','0')=='1')
