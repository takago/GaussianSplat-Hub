"""Run inside pinned GaussianArt image; exercise the actual configured planner."""
import json
import math
import os
import re
import signal
import time


def main():
    from gaussianart.settings import read_settings
    from gaussianart.planner import LLMConfig, OpenAIPlanner, PlannerError
    settings = read_settings(no_env_file=True)
    if not settings.get('GS_ART_LLM_BASE_URL') and not settings.get('GS_ART_LLM_MODEL'):
        print('LLM: offline mode (no request performed)')
        return 2
    try:
        config = LLMConfig.from_env(settings)
        # Check the inherited value even on older Art, whose settings reader
        # silently drops the new key. Never report success for ignored opt-out.
        requested = os.environ.get('GS_ART_LLM_VERIFY_TLS', '1')
        if requested not in ('0','1') or getattr(config, 'verify_tls', True) is not (requested == '1'):
            print('LLM: TLS setting unsupported or invalid; update GaussianArt to v0.1.6+')
            return 1
        planner = OpenAIPlanner(config)
    except Exception:
        print('LLM: invalid configuration or TLS trust setup')
        return 1
    # Bound total wall time as well as the upstream socket timeout.
    def timeout(*_):
        raise TimeoutError()
    signal.signal(signal.SIGALRM, timeout)
    signal.alarm(math.ceil(config.timeout) + 5)
    start = time.monotonic()
    schema = {'type':'object','properties':{'ok':{'type':'boolean'}},'required':['ok'],'additionalProperties':False}
    messages = [{'role':'system','content':'Return only JSON: {"ok":true}. No prose.'},
                {'role':'user','content':'Connection test. Return {"ok":true}.'}]
    try:
        response = planner.complete(messages, schema=schema)
        result = json.loads(response)
        if not isinstance(result, dict) or set(result) != {'ok'} or result['ok'] is not True:
            raise ValueError()
    except PlannerError as exc:
        match = re.match(r'LLM HTTP (\d{3});', str(exc))
        print('LLM: HTTP '+match[1] if match else 'LLM: request failed (network, TLS, timeout or response protocol)')
        return 1
    except Exception:
        print('LLM: timeout or invalid test JSON')
        return 1
    finally:
        signal.alarm(0)
    print(f'LLM: PASS ({time.monotonic()-start:.2f}s; streaming={config.stream}; response={config.response_mode}; TLS verification={requested})')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
