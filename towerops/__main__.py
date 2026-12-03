"""Offline command line for the shared tower ledger."""
import argparse
import json
import sqlite3
from contextlib import closing
from pathlib import Path

from . import crew, mount, structure
from .query import status
from .store import connect, decision, encode, execute, initialize, Reject

ACTIONS = {
    'mount': (mount, 'request reserve start receipt withdraw offload attest'),
    'crew': (crew, 'permit enter move exit weather handoff'),
    'structure': (structure, 'defect reinforce verify revoke accept restore'),
}
FIXTURES = Path(__file__).resolve().parent.parent / 'fixtures'


class JsonParser(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError(message)


def parser():
    root = JsonParser(prog='python3 -B -m towerops', description='共塔实装、垂直作业与结构责任簿')
    top = root.add_subparsers(dest='module', required=True)
    for name in ('init','demo'):
        p = top.add_parser(name, help='初始化数据库' if name == 'init' else '运行确定性联合演示')
        p.add_argument('--db',required=True)
        if name == 'init':
            p.add_argument('--fixture',type=Path,default=FIXTURES/'joint.json')
    for name,(_, actions) in ACTIONS.items():
        p = top.add_parser(name, help={'mount':'实装与附挂','crew':'登塔与交班','structure':'结构责任'}[name])
        sub = p.add_subparsers(dest='action',required=True)
        for action in (*actions.split(),'status'):
            call = sub.add_parser(action,help=action)
            call.add_argument('--db',required=True)
            if action == 'status':
                call.add_argument('--id')
                call.add_argument('--as-known-at')
                call.add_argument('--as-known-seq',type=int)
            else:
                call.add_argument('--input',required=True,type=Path)
    return root


def dispatch(db,module,action,body):
    return execute(db,f'{module} {action}',body,getattr(ACTIONS[module][0],action))


def main(argv=None):
    code = None
    try:
        args = parser().parse_args(argv)
        with closing(connect(args.db)) as db:
            version = db.execute('PRAGMA user_version').fetchone()[0]
            if args.module in ('init','demo'):
                if version:
                    result = decision('DATABASE_ALREADY_INITIALIZED',version=version)
                else:
                    path = args.fixture if args.module == 'init' else FIXTURES/'joint.json'
                    initialize(db,json.loads(path.read_text(encoding='utf-8')))
                    result = decision(schema=1, seq=1)
                    if args.module == 'demo':
                        from .demo import demo
                        result = demo(db)
            elif version != 1:
                result = decision('SCHEMA_VERSION',version=version)
            elif args.action == 'status':
                result = status(db,args.module,args.id,args.as_known_at,args.as_known_seq)
            else:
                result = dispatch(db,args.module,args.action,json.loads(args.input.read_text(encoding='utf-8')))
    except Reject as exc:
        result = exc.result
    except (ValueError,TypeError,KeyError,AttributeError,OSError,OverflowError) as exc:
        result,code = decision('INPUT_ERROR',detail=str(exc)),2
    except sqlite3.Error as exc:
        error = getattr(exc,'sqlite_errorcode',0) & 255
        if error in (sqlite3.SQLITE_BUSY,sqlite3.SQLITE_LOCKED):
            result,code = decision('DATABASE_BUSY',retryable=True),4
        else:
            result,code = decision('DATABASE_FAILURE',retryable=True,detail=str(exc)),4
    print(encode(result))
    return code if code is not None else (0 if result['ok'] else 3)


if __name__ == '__main__':
    raise SystemExit(main())
