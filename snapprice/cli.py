"""Bounded JSON in/out CLI; diagnostics never expose caller content."""
import argparse
import json
import sys
from .local import AgentError, MAX_REQUEST_BYTES, capabilities, evaluate, failure, parse_request

def emit(result):
    print(json.dumps(result, ensure_ascii=False, allow_nan=False))
    return 0 if result['status'] == 'success' else 2

class SafeParser(argparse.ArgumentParser):
    def error(self, message):
        self.exit(2, '명령과 옵션을 확인해주세요. snapprice --help로 사용법을 볼 수 있습니다.\n')

def main(argv=None):
    parser = SafeParser(prog='snapprice', description='로컬 구매 조건 판단 도구')
    commands = parser.add_subparsers(dest='command', required=True)
    decision = commands.add_parser('decide', help='stdin 또는 파일의 supplied JSON 비교')
    decision.add_argument('--input', metavar='FILE', help='생략하거나 -이면 stdin')
    importer = commands.add_parser('import', help='기존 수집 결과를 supplied 요청으로 변환')
    importer.add_argument('--source', choices=('kskill-naver', 'kskill-coupang'), required=True)
    importer.add_argument('--target', required=True)
    importer.add_argument('--quantity', type=int, default=1)
    importer.add_argument('--budget', type=int, default=0)
    importer.add_argument('--input', metavar='FILE')
    commands.add_parser('capabilities', help='로컬 기능 JSON')
    mcp = commands.add_parser('mcp', help='MCP stdio 서버')
    mcp.add_argument('--backend', choices=('local', 'http'), default='local')
    args = parser.parse_args(argv)
    if args.command == 'mcp':
        try:
            from .mcp import run
            run(args.backend)
            return 0
        except ImportError:
            print('MCP 의존성이 필요합니다. 소스에서 pip install ".[agent]"를 실행해주세요.', file=sys.stderr)
            return 2
        except Exception:
            print('MCP 서버를 시작하거나 유지하지 못했습니다. 설치와 backend 설정을 확인해주세요.', file=sys.stderr)
            return 2
    if args.command == 'capabilities':
        return emit(capabilities())
    try:
        if args.input and args.input != '-':
            with open(args.input, 'rb') as source:
                raw = source.read(MAX_REQUEST_BYTES + 1)
        else:
            raw = sys.stdin.buffer.read(MAX_REQUEST_BYTES + 1)
        payload = parse_request(raw)
        if args.command == 'import':
            try:
                from ._core.candidate_sources import prepare_candidates
            except ModuleNotFoundError as exc:
                if exc.name != 'snapprice._core':
                    raise
                from candidate_sources import prepare_candidates
            converted = prepare_candidates(payload, source=args.source, target_name=args.target,
                                           quantity=args.quantity, budget_krw=args.budget)
            print(json.dumps({key: converted[key] for key in ('warnings', 'rejected', 'imported_count')}, ensure_ascii=False), file=sys.stderr)
            print(json.dumps(converted['request'], ensure_ascii=False, allow_nan=False))
            return 0
        result = evaluate(payload)
    except AgentError as exc:
        result = failure(exc.code if exc.code in ('invalid_input', 'request_too_large', 'unsupported_mode') else 'invalid_input')
    except OSError:
        result = failure('input_unavailable')
    except (ValueError, TypeError, RecursionError, UnicodeError):
        result = failure('invalid_input')
    except Exception:
        result = failure('internal_error')
    if args.command == 'import':
        print(json.dumps(result, ensure_ascii=False), file=sys.stderr)
        return 2
    return emit(result)
