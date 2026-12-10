"""Git installer: independent support repair and transaction-safe base promotion."""
from pathlib import Path
import argparse,importlib.util,json,os,shutil,stat,sys,uuid
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
sys.path.insert(0,str(ROOT/'tools'))
from runtime_support import BODY_PROFILE,FULL_PROFILE,cache_dependency_files,prepared_lock,sha
from session_lock import app_lock
from git_transaction import ALLOWED,begin,promote,recover,store
from runtime_verification import reuse as reuse_verification,save as save_verification,inventory as runtime_inventory

CONTRACTS={'lock_sha256':'installer/runtime-lock.json','registry_sha256':'mocap/runtime_registry.py',
           'support_sha256':'installer/git-support-lock.json','assets_sha256':'installer/external-assets.json'}
SUPPORT_ROOTS={'runtime_character','tools/bin','third_party/KimodoMotionCorrection/bin'}
BODY_PENDING='Run install.cmd --profile gvhmr-body to complete or retry.\n'
FULL_PENDING='Run install.cmd to complete or retry.\n'

def check_install_profile(root,profile,pending):
    """Refuse a profile switch before marking the live installation incomplete."""
    receipt=root/'SETUP_RECEIPT.json';journal=pending.with_name('git-promotion.json')
    has_receipt=os.path.lexists(receipt)
    if has_receipt:
        try:
            installed=json.loads(receipt.read_text(encoding='utf8')).get('profile',FULL_PROFILE)
        except (OSError,ValueError,AttributeError) as exc:
            raise RuntimeError('Cannot determine the existing installation profile. The installation was preserved.') from exc
    elif pending.is_file():
        installed=BODY_PROFILE if pending.read_text(encoding='utf8')==BODY_PENDING else FULL_PROFILE
    elif os.path.lexists(journal) or os.path.lexists(pending.with_name('git-runtime-state.json')):
        installed=FULL_PROFILE  # Legacy installer state with no profile marker.
    else:
        installed=None
    if (has_receipt or installed is not None) and installed!=profile:
        retry='install.cmd --profile gvhmr-body' if installed==BODY_PROFILE else 'install.cmd' if installed==FULL_PROFILE else 'the original installer'
        raise RuntimeError(f'Cannot switch installation profiles in place. Use {retry} here or a separate checkout for {profile}.')
    if profile==BODY_PROFILE:
        if os.path.lexists(journal):
            # Never roll back a transaction which can touch excluded runtimes.
            transaction=json.loads(journal.read_text(encoding='utf8'))
            allowed=SUPPORT_ROOTS|{'runtime','runtime_gui'}
            if any(entry['name'] not in allowed for entry in transaction['moves']):
                raise RuntimeError('Existing runtime promotion does not belong to the GVHMR body profile. It was preserved.')
        elif not has_receipt:
            conflicts=[name for name in sorted(ALLOWED) if os.path.lexists(root/name)]
            if conflicts:
                raise RuntimeError('Use a separate checkout for GVHMR body. Existing unmanaged runtime files were preserved: '+', '.join(conflicts))

def source_snapshot():
    names=[*CONTRACTS.values(),'installer/engine.py','installer/verify_runtime.py',
           'tools/runtime_support.py','tools/git_managed_install.py','tools/runtime_verification.py',
           'tools/stage_assets.py','tools/support_components.py','tools/pinned_download.py']
    names.extend(p.relative_to(ROOT).as_posix() for p in (ROOT/'installer/runtime_sources').rglob('*') if p.is_file() and p.suffix not in ('.pyc','.pyo'))
    return {name:sha(ROOT/name) for name in names}

def assert_sources(snapshot):
    if source_snapshot()!=snapshot:
        raise RuntimeError('Installation source changed while setup was running. Close other updates/editors and rerun install.cmd.')

def atomic(path,value):
    temp=path.with_name(path.name+'.partial');temp.write_text(json.dumps(value,indent=2),encoding='utf8');os.replace(temp,path)

def setup(argv=None):
    parser=argparse.ArgumentParser(allow_abbrev=False)
    parser.add_argument('--assets-root',type=Path,help='Local root containing the pinned third_party auxiliary files (defaults to the checkout in offline mode).')
    parser.add_argument('--offline',action='store_true',help='Use only local pinned installer inputs. Skip optional support preparation.')
    parser.add_argument('--verify-all',action='store_true',help='Recheck all installed runtime RECORD hashes and imports, ignoring recent verification metadata.')
    parser.add_argument('--profile',choices=(FULL_PROFILE,BODY_PROFILE),default=FULL_PROFILE,
                        help='Install all base runtimes (default) or only the shared GVHMR body runtime and GUI. Profiles cannot be switched in place.')
    args=parser.parse_args(argv);body=args.profile==BODY_PROFILE
    folder=ROOT/'.setup';resources=folder/'bootstrap-git'
    cache_dependency_files(ROOT)
    from stage_assets import stage as stage_assets
    with app_lock(ROOT):
        pending=folder/'git-sync.pending'
        check_install_profile(ROOT,args.profile,pending)
        marker=pending.with_suffix('.pending.partial');marker.write_text(BODY_PENDING if body else FULL_PENDING,encoding='utf8');os.replace(marker,pending)
        frozen=source_snapshot()
        lock=prepared_lock(resources,profile=args.profile)
        for origin,name in [(ROOT/'installer/engine.py','engine.py'),(ROOT/'installer/verify_runtime.py','verify_runtime.py'),(ROOT/'mocap/runtime_registry.py','runtime_registry.py')]:
            shutil.copy2(origin,resources/name)
        spec=importlib.util.spec_from_file_location('git_setup_engine',resources/'engine.py');engine=importlib.util.module_from_spec(spec);spec.loader.exec_module(engine)
        if recover(ROOT,engine.remove_owned):print('Recovered an interrupted runtime update.',flush=True)
        available=shutil.disk_usage(ROOT).free
        print('Free disk: %.1f GiB; fresh runtime installation estimate: %.1f GiB' % (available/1024**3,lock['fresh_free_bytes_required']/1024**3),flush=True)
        if not (ROOT/'SETUP_RECEIPT.json').exists() and available<lock['fresh_free_bytes_required']:
            raise OSError('Insufficient free space for the runtime installation.')
        support_path=ROOT/'installer/git-support-lock.json'
        support=json.loads(support_path.read_text(encoding='utf8'))
        roots=SUPPORT_ROOTS
        state_file=folder/'git-runtime-state.json'
        try:
            previous=json.loads(state_file.read_text(encoding='utf8'))
            inventory=previous['support_inventory']
            def unchanged(row):
                path=ROOT/row['path'];st=path.stat()
                return path.is_file() and not (st.st_file_attributes&stat.FILE_ATTRIBUTE_REPARSE_POINT) and [st.st_size,st.st_mtime_ns]==row['stat']
            support_ready=(previous['support_sha256']==sha(support_path) and bool(inventory) and all(unchanged(row) for row in inventory))
        except (OSError,ValueError,KeyError,TypeError):support_ready=False
        support_stage=folder/('git-support-'+uuid.uuid4().hex)
        if args.offline:stage_assets(args.assets_root,ROOT,verify_only=True)
        try:
            if not support_ready:
                support_stage.mkdir()
                from support_components import stage as stage_support
                stage_support(support_stage, resources/'support-downloads', support, offline=args.offline)
            if not args.offline:stage_assets(args.assets_root,ROOT,download=args.assets_root is None)
            logs=folder/'logs';logs.mkdir(exist_ok=True)
            ids=engine.group_ids(lock)
            checked,retained=reuse_verification(ROOT,lock,ids,args.verify_all)
            reused=engine.reusable_groups(ROOT,lock,None,logs,checked=checked)
            stage,reports=engine.install_runtimes(ROOT,resources,lock,None,reused,offline=args.offline)
            runtime_targets={g['key']:g['target'] for g in lock['groups']}
            names=[*runtime_targets.values(),*sorted(roots)]
            if not (ROOT/'SETUP_RECEIPT.json').is_file():
                conflicts=[name for name in names if (ROOT/name).exists()]
                if conflicts:raise RuntimeError('Existing unmanaged runtime files were preserved: '+', '.join(conflicts))
            for name in names:
                dest=ROOT/name
                if dest.exists() and (dest.is_symlink() or dest.stat().st_file_attributes&stat.FILE_ATTRIBUTE_REPARSE_POINT):
                    raise RuntimeError('A runtime path is a link; refusing to replace it: '+str(dest))
            receipt=ROOT/'SETUP_RECEIPT.json';state=folder/'git-runtime-state.json'
            assert_sources(frozen)
            for group in lock['groups']:
                key=group['key']
                if key in retained and runtime_inventory(ROOT,group['target'])!=retained[key]['files']:
                    raise RuntimeError('Runtime files changed during setup: '+key+'. Rerun install.cmd --verify-all.')
            if args.offline and args.assets_root:
                stage_assets(args.assets_root,ROOT)
        except BaseException:
            # Support stages are unique and not yet referenced by a promotion.
            # Avoid accumulating full Blender extractions on offline cache misses.
            if args.offline and support_stage.exists():engine.remove_owned(folder,support_stage)
            raise
        journal,transaction=begin(ROOT)
        try:
            reused_targets={runtime_targets[key] for key in reused}
            for name in names:
                if name in reused_targets:continue
                incoming=(stage/name) if name in runtime_targets.values() else (support_stage/name)
                if not incoming.exists():continue
                promote(ROOT,journal,transaction,name,incoming)
            receipt_data=dict(schema=1,id=lock['id'],version=lock['version'],runtimes=reports,group_ids=ids,models_included=False)
            if body:receipt_data['profile']=BODY_PROFILE
            atomic(receipt,receipt_data)
            inventory=[]
            for name in sorted(roots):
                for path in sorted((ROOT/name).rglob('*')):
                    if path.is_file():
                        st=path.stat();inventory.append(dict(path=path.relative_to(ROOT).as_posix(),stat=[st.st_size,st.st_mtime_ns]))
            atomic(state,dict(**{key:frozen[name] for key,name in CONTRACTS.items()},support_inventory=inventory))
            assert_sources(frozen)
            transaction['committed']=True;store(journal,transaction)
        except BaseException:
            recover(ROOT,engine.remove_owned)
            raise
        recover(ROOT,engine.remove_owned)
        # A failure in an independent live/camera capability must not mark the
        # already committed, compatible base installation as incomplete.
        pending.unlink(missing_ok=True)
        if support_stage.exists():engine.remove_owned(folder,support_stage)
        try:save_verification(ROOT,lock,ids,reports,retained)
        except (OSError,ValueError) as exc:
            print('Recent verification metadata could not be saved; the next install will fully verify: '+str(exc),flush=True)
        if body:
            print(('Offline ' if args.offline else '')+'GVHMR body installation complete. Optional camera alignment and FastCam preparation were skipped.',flush=True)
        elif args.offline:
            print('Offline base installation complete. Optional camera alignment and FastCam preparation were skipped.',flush=True)
        else:
            from tools.optional_support import prepare as prepare_support
            prepare_support(ROOT)

if __name__=='__main__':setup()
