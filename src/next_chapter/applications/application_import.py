"""Plan and import archived applications from local company folders."""
import argparse
import json
import sqlite3
from contextlib import closing
from datetime import date, datetime
from pathlib import Path

from next_chapter.jobs.job_search import normalized_title


def company_key(company):
    return normalized_title(company)


def plan_import(conn, folder, start, end):
    if start > end:
        raise ValueError('The --from date must not be after the --to date.')
    existing = {company_key(name):name for (name,) in conn.execute('SELECT company FROM applications')}
    rows, skipped = [], []
    for directory in sorted(Path(folder).iterdir(), key=lambda path:path.name.casefold()):
        if not directory.is_dir() or directory.is_symlink():
            continue
        name = directory.name
        key = company_key(name)
        if name.casefold() == 'pdfs':
            skipped.append({'folder':name,'reason':'Shared PDF directory'})
            continue
        if key in existing:
            skipped.append({'folder':name,'reason':'Application already recorded for '+existing[key]})
            continue
        pdfs = [file for file in directory.iterdir()
                if file.suffix.casefold()=='.pdf' and file.is_file() and not file.is_symlink()]
        if not pdfs:
            skipped.append({'folder':name,'reason':'No PDF in the company folder'})
            continue
        earliest = min(pdfs, key=lambda file:(file.stat().st_mtime,file.name))
        day = date.fromtimestamp(earliest.stat().st_mtime)
        if not start <= day <= end:
            skipped.append({'folder':name,'reason':f'Earliest PDF date {day} is outside {start} to {end}'})
            continue
        rows.append(dict(folder=name,company=name,date_applied=day.isoformat(),
                         status='No response',source='imported'))
        existing[key]=name
    return dict(before=conn.execute('SELECT COUNT(*) FROM applications').fetchone()[0],rows=rows,skipped=skipped)


def import_archived(conn, folder, start, end, expected):
    with conn:
        conn.execute('BEGIN IMMEDIATE')
        current = plan_import(conn,folder,start,end)
        if current != expected:
            raise ValueError('The import plan changed. Review the new plan before importing.')
        if current['rows']:
            columns = {column[1] for column in conn.execute('PRAGMA table_info(applications)')}
            if 'source' not in columns:
                conn.execute("ALTER TABLE applications ADD COLUMN source TEXT NOT NULL DEFAULT ''")
            conn.executemany(
                """INSERT INTO applications(company,role,date_applied,status,source)
                   VALUES (:company,'Role unrecorded',:date_applied,:status,:source)""", current['rows'])
        return current['before']+len(current['rows'])


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('database', type=Path)
    parser.add_argument('folders', type=Path)
    parser.add_argument('--from', dest='start', required=True, type=date.fromisoformat, metavar='YYYY-MM-DD')
    parser.add_argument('--to', dest='end', required=True, type=date.fromisoformat, metavar='YYYY-MM-DD')
    parser.add_argument('--apply-plan', type=Path)
    args=parser.parse_args()
    database=args.database.resolve()
    with closing(sqlite3.connect(database.as_uri()+'?mode=ro',uri=True)) as source:
        try:
            plan=plan_import(source,args.folders,args.start,args.end)
        except ValueError as error:
            parser.error(str(error))
        if not args.apply_plan:
            print(json.dumps(plan,ensure_ascii=False,indent=2))
            return
        if plan!=json.loads(args.apply_plan.read_text()):
            parser.error('Import plan changed. Review a fresh dry run.')
        folder=database.parent/'backups'
        folder.mkdir(mode=0o700,exist_ok=True)
        backup=folder/f'tracker-{datetime.now():%Y%m%d-%H%M%S}.sqlite3'
        try:
            backup.touch(mode=0o600,exist_ok=False)
        except FileExistsError:
            parser.error(f'The backup {backup.name} already exists, so nothing was imported; run the command again.')
        with closing(sqlite3.connect(backup)) as destination:
            source.backup(destination)
            if destination.execute('PRAGMA integrity_check').fetchone()!=('ok',):
                raise RuntimeError('Backup integrity check failed.')
    with closing(sqlite3.connect(database.as_uri()+'?mode=rw',uri=True)) as conn:
        after=import_archived(conn,args.folders,args.start,args.end,plan)
    print(json.dumps(dict(backup=str(backup),before=plan['before'],after=after,imported=len(plan['rows'])),ensure_ascii=False))


if __name__=='__main__':
    main()
