from pathlib import Path
import os, sqlite3, json, hmac, uuid, base64, io
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
import requests
import streamlit as st

st.set_page_config(page_title="Ligday Xmas Bonanza", page_icon="🎄", layout="wide")
TZ = ZoneInfo("America/Los_Angeles")
GAME_DATE = "2026-12-25"
EARLY_DATE = "2026-12-24"
LATE_DEADLINE = datetime(2026, 12, 25, 9, 0, tzinfo=TZ)
EARLY_DEADLINE = datetime(2026, 12, 24, 17, 15, tzinfo=TZ)
ADMIN_LATE_LIMIT = 2
POOL_ID = "ligday-xmas-2026"
EXPECTED = {
    4: ("Houston Texans", "Philadelphia Eagles"),
    1: ("Green Bay Packers", "Chicago Bears"),
    2: ("Buffalo Bills", "Denver Broncos"),
    3: ("Los Angeles Rams", "Seattle Seahawks"),
}
POSITIONS = ["Lock", "Parlay 1", "Parlay 2", "Parlay 3", "Other"]
MARKETS = ["spread", "total"]


def secret(k, default=""):
    try:
        return str(st.secrets.get(k, os.getenv(k, default)))
    except Exception:
        return os.getenv(k, default)

DB_URL = secret("XMAS_DATABASE_URL")

class DB:
    def __init__(self):
        self.pg = bool(DB_URL)
        if self.pg:
            import psycopg
            self.conn = psycopg.connect(DB_URL, autocommit=True)
        else:
            # Preserve data if the previous release was already deployed.
            db_path = Path("xmas_bonanza.sqlite3")
            legacy_path = Path("xmas_bondanza.sqlite3")
            if legacy_path.exists():
                db_path = legacy_path
            self.conn = sqlite3.connect(str(db_path), check_same_thread=False)
            self.conn.row_factory = sqlite3.Row
            self.conn.execute("PRAGMA foreign_keys=ON")

    def rows(self, q, args=()):
        if self.pg:
            from psycopg.rows import dict_row
            with self.conn.cursor(row_factory=dict_row) as c:
                c.execute(q.replace("?", "%s"), args)
                return c.fetchall()
        return [dict(r) for r in self.conn.execute(q, args).fetchall()]

    def execute(self, q, args=()):
        c = self.conn.cursor()
        try:
            c.execute(q.replace("?", "%s") if self.pg else q, args)
            if not self.pg: self.conn.commit()
        finally:
            c.close()

    def create_post(self, values, options):
        from contextlib import nullcontext
        with (self.conn.transaction() if self.pg else self.conn):
            with_cursor = self.conn.cursor()
            try:
                q='INSERT INTO comments(id,name,message,photo,created_at) VALUES(?,?,?,?,?)'
                with_cursor.execute(q.replace('?', '%s') if self.pg else q, values)
                if options:
                    q='INSERT INTO comment_polls(post_id,options) VALUES(?,?)'
                    with_cursor.execute(q.replace('?', '%s') if self.pg else q, (values[0],json.dumps(options)))
            finally:
                with_cursor.close()


def render_poll(db, post_id, options):
    st.markdown('**Cast your vote**')
    with st.form('vote_'+post_id, clear_on_submit=True):
        voter=st.text_input('Your name',max_chars=60)
        choice=st.radio('Select one answer',range(len(options)),format_func=lambda i:options[i],index=None)
        voted=st.form_submit_button('Submit Vote')
    if voted:
        name=' '.join(voter.split())
        if not name or choice is None:
            st.error('Enter your name and select an answer.')
        else:
            try:
                key=name.casefold()
                if db.rows('SELECT name FROM poll_votes WHERE post_id=? AND voter_key=?',(post_id,key)):
                    st.warning('This name has already voted in this poll.')
                else:
                    db.execute('INSERT INTO poll_votes(post_id,voter_key,name,choice,created_at) VALUES(?,?,?,?,?)', (post_id,key,name,choice,datetime.now(timezone.utc).isoformat()))
                    st.rerun()
            except Exception:
                st.error('Vote could not be saved. The poll may have been removed or this name has already voted.')
    votes=db.rows('SELECT name,choice FROM poll_votes WHERE post_id=? ORDER BY created_at',(post_id,))
    st.markdown(f'**Current poll results — {len(votes)} votes**')
    left,right=st.columns([3,2])
    with left:
        for i,option in enumerate(options):
            count=sum(v['choice']==i for v in votes)
            fraction=count/len(votes) if votes else 0.0
            st.text(f'{option} — {count} ({fraction:.0%})')
            st.progress(fraction)
    with right:
        st.markdown('**Who voted for what**')
        for i,option in enumerate(options):
            st.text(option)
            st.text(', '.join(v['name'] for v in votes if v['choice']==i) or 'No votes yet')


PHOTO_REACTIONS = ("👍", "👎", "❤️", "😂", "😮", "😢", "😡", "🔥", "🍻", "Can't beat fun", "Zero retard", "Half retard", "Full retard")

def render_photo_reactions(db, item, kind, photo):
    import hashlib
    digest=hashlib.sha256(photo.encode()).hexdigest()
    photo_id = kind + ':' + item['id'] + ':' + digest
    if 'photo_reactor' not in st.session_state:
        st.session_state['photo_reactor'] = uuid.uuid4().hex
    reactor = st.session_state['photo_reactor']
    votes = db.rows('SELECT reaction, reactor FROM photo_reactions WHERE photo_id=?', (photo_id,))
    left, right = st.columns([3, 2])
    with left:
        st.image(base64.b64decode(photo), width=400)
    with right, st.container(key="photo_reaction_" + kind + "_" + item['id'] + "_" + digest):
        st.markdown("<style>[class*=st-key-photo_reaction_] button {border-radius: 999px;} [class*=st-key-photo_reaction_] button:hover {transform: scale(1.04);}</style>", unsafe_allow_html=True)
        st.caption('React to photo — click a bubble to add or remove your reaction.')
        for start in range(0, len(PHOTO_REACTIONS), 3):
            cols = st.columns(3) if start < 9 else st.columns(1)
            group = PHOTO_REACTIONS[start:start+3]
            for i, reaction in enumerate(group):
                count = sum(v['reaction'] == reaction for v in votes)
                active = any(v['reaction'] == reaction and v['reactor'] == reactor for v in votes)
                with cols[i if start < 9 else 0]:
                    if st.button(f'{reaction} {count}', key=f'react_{photo_id}_{start+i}', type='primary' if active else 'secondary', help=f'React: {reaction}'):
                        table = 'comments' if kind == 'post' else 'comment_replies'
                        current = db.rows(f'SELECT photo FROM {table} WHERE id=?', (item['id'],))
                        if current and photo in media_items(current[0]['photo']):
                            if active:
                                db.execute('DELETE FROM photo_reactions WHERE photo_id=? AND reactor=? AND reaction=?', (photo_id, reactor, reaction))
                            else:
                                db.execute('INSERT INTO photo_reactions(photo_id,reactor,reaction) VALUES(?,?,?) ON CONFLICT DO NOTHING', (photo_id, reactor, reaction))
                        st.rerun()

VIDEO_TYPES = ['mp4','mov','avi','mkv','webm','m4v']
MEDIA_TYPES = ['jpg','jpeg','png','webp'] + VIDEO_TYPES
VIDEO_PREFIX = 'video/mp4:'
MEDIA_GROUP_PREFIX = 'media/v1:'
MAX_MEDIA_FILES = 5
MAX_MEDIA_BYTES = 200 * 1024 * 1024


def media_items(stored):
    # Legacy images and videos use their original string unchanged. Albums
    # are a tagged JSON list in that same database field; no schema migration.
    if not stored:
        return []
    if stored.startswith(MEDIA_GROUP_PREFIX):
        items=json.loads(stored[len(MEDIA_GROUP_PREFIX):])
        if not isinstance(items,list) or not items or any(not isinstance(x,str) or not x for x in items):
            raise ValueError('Invalid photo album.')
        return list(dict.fromkeys(items))
    return [stored]


def pack_media(items):
    items=list(dict.fromkeys(items))
    if not items:
        return ''
    if len(items)==1:
        return items[0]
    return MEDIA_GROUP_PREFIX + json.dumps(items,separators=(',',':'))

def prepare_video(upload):
    import subprocess, tempfile
    import imageio_ffmpeg
    if upload.size > 30*1024*1024:
        raise ValueError('Video must be 30 MB or smaller.')
    with tempfile.TemporaryDirectory() as folder:
        source = Path(folder) / ('input.' + upload.name.rsplit('.',1)[-1].lower())
        target = Path(folder) / 'output.mp4'
        source.write_bytes(upload.getvalue())
        cmd = [imageio_ffmpeg.get_ffmpeg_exe(), '-nostdin', '-v', 'error', '-y', '-i', str(source), '-map', '0:v:0', '-map', '0:a:0?', '-vf', 'scale=1280:720:force_original_aspect_ratio=decrease:force_divisible_by=2', '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-preset', 'fast', '-crf', '25', '-c:a', 'aac', '-b:a', '96k', '-movflags', '+faststart', '-fs', str(30*1024*1024), str(target)]
        try:
            result = subprocess.run(cmd, capture_output=True, timeout=120)
        except subprocess.TimeoutExpired:
            raise ValueError('Video conversion timed out. Try a shorter clip.')
        if result.returncode or not target.exists() or not target.stat().st_size:
            raise ValueError('Unable to convert this video. Try another file.')
        if target.stat().st_size >= 29*1024*1024:
            raise ValueError('Converted video is too large. Try a shorter clip.')
        return VIDEO_PREFIX + base64.b64encode(target.read_bytes()).decode('ascii')

def render_comment_media(db, item, kind, with_reactions=True):
    try:
        items=media_items(item['photo'])
    except (ValueError, TypeError):
        st.warning('This media attachment could not be opened.')
        return
    for photo in items:
        try:
            if photo.startswith(VIDEO_PREFIX):
                st.video(base64.b64decode(photo[len(VIDEO_PREFIX):]), format='video/mp4')
            elif with_reactions:
                render_photo_reactions(db,item,kind,photo)
            else:
                st.image(base64.b64decode(photo),width=400)
        except (ValueError, TypeError):
            st.warning('One media attachment could not be opened.')


def prepare_photo(upload):
    from PIL import Image, ImageOps
    with Image.open(io.BytesIO(upload.getvalue())) as im:
        if im.width*im.height > 50000000:
            raise ValueError('Photo resolution is too large. Please resize it below 50 megapixels.')
        im=ImageOps.exif_transpose(im).convert('RGB')
        im.thumbnail((1200,1200))
        buf=io.BytesIO()
        im.save(buf,format='JPEG',quality=85)
        return base64.b64encode(buf.getvalue()).decode('ascii')


def prepare_comment(author, message, uploads):
    # Accept legacy single-file callers as well as the multi-file uploader.
    files=list(uploads) if isinstance(uploads,(list,tuple)) else ([uploads] if uploads is not None else [])
    if not author.strip() or not (message.strip() or files):
        raise ValueError('Enter your name and a comment, photo or video.')
    if len(files)>MAX_MEDIA_FILES:
        raise ValueError('Upload no more than five attachments per post or reply.')
    if sum(f.size for f in files)>MAX_MEDIA_BYTES:
        raise ValueError('Combined uploads must be 200 MB or smaller.')
    extensions=[f.name.rsplit('.',1)[-1].lower() for f in files]
    if any(ext not in MEDIA_TYPES for ext in extensions):
        raise ValueError('Unsupported attachment type.')
    videos=sum(ext in VIDEO_TYPES for ext in extensions)
    if videos>1:
        raise ValueError('Only one video is allowed per post or reply.')
    if any(f.size>30*1024*1024 for f,ext in zip(files,extensions) if ext in VIDEO_TYPES):
        raise ValueError('Video must be 30 MB or smaller.')
    media=[]
    for upload,ext in zip(files,extensions):
        media.append(prepare_video(upload) if ext in VIDEO_TYPES else prepare_photo(upload))
    return pack_media(media)


def init(db):
    db.execute("CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
    db.execute("CREATE TABLE IF NOT EXISTS games (slot INTEGER PRIMARY KEY, espn_id TEXT, away TEXT NOT NULL DEFAULT '', home TEXT NOT NULL DEFAULT '', spread_home REAL, total_line REAL, away_score INTEGER, home_score INTEGER, status TEXT NOT NULL DEFAULT 'scheduled', kickoff TEXT)")
    db.execute("CREATE TABLE IF NOT EXISTS entries (name TEXT PRIMARY KEY, picks TEXT NOT NULL, tiebreak INTEGER NOT NULL, created_at TEXT NOT NULL)")
    db.execute('CREATE UNIQUE INDEX IF NOT EXISTS entries_name_ci ON entries(lower(name))')
    db.execute("CREATE TABLE IF NOT EXISTS comments (id TEXT PRIMARY KEY, name TEXT NOT NULL, message TEXT NOT NULL, photo TEXT NOT NULL, created_at TEXT NOT NULL)")
    db.execute("CREATE TABLE IF NOT EXISTS comment_replies (id TEXT PRIMARY KEY, parent_id TEXT NOT NULL, name TEXT NOT NULL, message TEXT NOT NULL, photo TEXT NOT NULL, created_at TEXT NOT NULL)")
    db.execute("CREATE INDEX IF NOT EXISTS comment_replies_parent ON comment_replies(parent_id)")
    db.execute("CREATE TABLE IF NOT EXISTS comment_polls (post_id TEXT PRIMARY KEY REFERENCES comments(id) ON DELETE CASCADE, options TEXT NOT NULL)")
    db.execute("CREATE TABLE IF NOT EXISTS poll_votes (post_id TEXT NOT NULL REFERENCES comment_polls(post_id) ON DELETE CASCADE, voter_key TEXT NOT NULL, name TEXT NOT NULL, choice INTEGER NOT NULL, created_at TEXT NOT NULL, PRIMARY KEY(post_id,voter_key))")
    db.execute("CREATE TABLE IF NOT EXISTS photo_reactions (photo_id TEXT NOT NULL, reactor TEXT NOT NULL, reaction TEXT NOT NULL, PRIMARY KEY(photo_id,reactor,reaction))")
    for i in range(1,5):
        if not db.rows("SELECT slot FROM games WHERE slot=?",(i,)):
            db.execute("INSERT INTO games(slot) VALUES (?) ON CONFLICT DO NOTHING",(i,))
    if not db.rows("SELECT key FROM settings WHERE key='deadline'"):
        db.execute("INSERT INTO settings(key,value) VALUES('deadline','2026-12-25T09:00') ON CONFLICT DO NOTHING")
    if not db.rows("SELECT key FROM settings WHERE key='published'"):
        db.execute("INSERT INTO settings(key,value) VALUES('published','false') ON CONFLICT DO NOTHING")


def setting(db,k):
    a=db.rows("SELECT value FROM settings WHERE key=?",(k,))
    return a[0]['value'] if a else ''

def set_setting(db,k,v):
    db.execute("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",(k,str(v)))

def games(db):
    return db.rows("SELECT * FROM games ORDER BY CASE WHEN slot=4 THEN 0 ELSE slot END")

def markets(gs):
    out={}
    for g in gs:
        if g['home'] and g['away']:
            for kind in MARKETS:
                line=g['spread_home'] if kind=='spread' else g['total_line']
                if line is None: continue
                key=f"{g['slot']}:{kind}"
                if kind=='spread':
                    label=f"{g['away']} @ {g['home']} — Spread ({g['home']} {float(line):+g})"
                    sides=[g['away'],g['home']]
                else:
                    label=f"{g['away']} @ {g['home']} — Total ({float(line):g})"
                    sides=['Over','Under']
                out[key]={'game':g,'kind':kind,'line':float(line),'label':label,'sides':sides}
    return out


def outcome(m, side, hypothetical=None):
    g=m['game']; status=g['status']; a=g['away_score']; h=g['home_score']
    final=status=='final'
    if a is not None and h is not None and m['kind']=='total':
        current=a+h
        if current > m['line']:
            return 'W' if side=='Over' else 'L'
    if final and a is not None and h is not None:
        value=(h+m['line']-a) if m['kind']=='spread' else (a+h-m['line'])
        if abs(value)<1e-8: return 'P'
        winning_side=(g['home'] if value>0 else g['away']) if m['kind']=='spread' else ('Over' if value>0 else 'Under')
        return 'W' if side==winning_side else 'L'
    if hypothetical:
        key=f"{g['slot']}:{m['kind']}"
        selected=hypothetical.get(key)
        if selected and selected!='Unresolved':
            return 'W' if side==selected else 'L'
    return '?'


def score(picks, ms, hypothetical=None):
    results=[]
    for p in picks:
        m=ms.get(p.get('market',''))
        results.append(outcome(m,p.get('side',''),hypothetical) if m else '?')
    earned=sum((3 if i==0 else 1) for i,r in enumerate(results) if r=='W')
    bonus=5 if all(r=='W' for r in results[1:4]) else 0
    return earned+bonus, results, bonus


def load_entries(db):
    return [{**e,'picks':json.loads(e['picks'])} for e in db.rows('SELECT * FROM entries ORDER BY created_at')]


def scoreboard(gs, es, ms, hypothetical=None):
    final_game=next((g for g in gs if g["slot"]==3),None)
    tiebreak_total=(final_game['away_score']+final_game['home_score']) if final_game and final_game['status']=='final' and final_game['away_score'] is not None and final_game['home_score'] is not None else None
    result=[]
    for e in es:
        pts,rs,bonus=score(e['picks'],ms,hypothetical)
        result.append({'Name':e['name'],'Points':pts,'Lock':('3' if rs[0]=='W' else 'X' if rs[0] in ('L','P') else '—'),
            'Parlay 1':('1' if rs[1]=='W' else 'X' if rs[1] in ('L','P') else '—'),
            'Parlay 2':('1' if rs[2]=='W' else 'X' if rs[2] in ('L','P') else '—'),
            'Parlay 3':('1' if rs[3]=='W' else 'X' if rs[3] in ('L','P') else '—'),
            'Bonus':(str(bonus) if bonus else 'X' if any(x in ('L','P') for x in rs[1:4]) else '—'),
            'Other':('1' if rs[4]=='W' else 'X' if rs[4] in ('L','P') else '—'),
            'Tiebreak pick':e['tiebreak'],'Tiebreak distance':abs(e['tiebreak']-tiebreak_total) if tiebreak_total is not None else None})
    result.sort(key=lambda x:(-x['Points'], x['Tiebreak distance'] if x['Tiebreak distance'] is not None else 99999, x['Name'].lower()))
    for i,r in enumerate(result):
        r['Rank']=result[i-1]['Rank'] if i and (r['Points'],r['Tiebreak distance'])==(result[i-1]['Points'],result[i-1]['Tiebreak distance']) else i+1
    return result


TEAM_ABBREVIATIONS = {
    'Green Bay Packers':'GB', 'Chicago Bears':'CHI',
    'Buffalo Bills':'BUF', 'Denver Broncos':'DEN',
    'Los Angeles Rams':'LAR', 'Seattle Seahawks':'SEA',
    'Houston Texans':'HOU', 'Philadelphia Eagles':'PHI',
}


def compact_pick_label(m, side):
    g=m['game']
    if m['kind']=='spread':
        line=m['line'] if side==g['home'] else -m['line']
        return f"{TEAM_ABBREVIATIONS.get(side,side)} {line:+g}"
    away=TEAM_ABBREVIATIONS.get(g['away'],g['away'])
    home=TEAM_ABBREVIATIONS.get(g['home'],g['home'])
    return f"{away}-{home} {'O' if side=='Over' else 'U'}{m['line']:g}"


def leaderboard_height(row_count):
    # Enough space for the header and every participant rather than the
    # dataframe's default ten-row viewport.
    return min(10000, 42+30*row_count)


def render_compact_leaderboard(frame):
    widths={'Rank':50,'Name':145,'Lock':145,'Parlay 1':145,'Parlay 2':145,
            'Parlay 3':145,'Other':145,'Bonus':60,'Points':66,
            'Christmas Eve points':66,'Tiebreak pick':62,'Tiebreak distance':66}
    labels={'Christmas Eve points':'Points','Tiebreak pick':'TB','Tiebreak distance':'Diff'}
    help_text={'Christmas Eve points':'Points earned from the Christmas Eve game only',
               'Tiebreak pick':'Participant’s prediction for the combined Rams–Seahawks final score',
               'Tiebreak distance':'Absolute difference from the actual combined final score'}
    config={c:st.column_config.Column(label=labels.get(c,c),width=widths.get(c,100),
                                      help=help_text.get(c)) for c in frame.columns}
    def color(v):
        status=str(v).rsplit(' | ',1)[-1]
        return 'color: #b91c1c' if status=='X' else 'color: #15803d' if status in ('1','2','3','5') else ''
    try:
        styled=frame.style.map(color,subset=[c for c in POSITIONS+['Bonus'] if c in frame.columns])
    except ImportError:
        styled=frame  # Formatting is optional; do not block the scoreboard.
    st.dataframe(styled,hide_index=True,use_container_width=True,
                 column_config=config,row_height=30,height=leaderboard_height(len(frame)))
    st.caption('O = Over • U = Under • X = no points • — = pending or not selected')


def selections_pdf(gs, es, ms):
    from io import BytesIO
    from reportlab.pdfgen import canvas
    from reportlab.lib.pagesizes import letter
    from reportlab.lib import colors
    from reportlab.lib.utils import simpleSplit
    from reportlab.pdfbase.pdfmetrics import stringWidth
    buf = BytesIO()
    c = canvas.Canvas(buf, pagesize=letter)
    c.setTitle("Ligday Xmas Bonanza - Everyone's Selections")
    board = scoreboard(gs, es, ms)
    entries = {e['name']: e for e in es}
    final = all(g['status'] == 'final' for g in gs)
    abbreviations = {'Green Bay Packers':'GB','Los Angeles Rams':'LAR','Chicago Bears':'CHI','Houston Texans':'HOU','Philadelphia Eagles':'PHI','Denver Broncos':'DEN','Seattle Seahawks':'SEA','Buffalo Bills':'BUF'}
    def short(team):
        return abbreviations.get(team, team)
    widths = [80, 73, 73, 73, 73, 73, 42, 35, 42]
    # 564 points across, with 24-point margins.
    headers = ['Name','Lock','Parlay 1','Parlay 2','Parlay 3','Other','Tie','Bonus','Final' if final else 'Current']
    rows = []
    for r in board:
        e = entries[r['Name']]
        cells = [(e['name'], None)]
        for pos, pick in zip(POSITIONS, e['picks']):
            m = ms.get(pick['market'])
            side = pick['side']
            if m:
                g = m['game']
                if m['kind'] == 'spread':
                    line = m['line'] if side == g['home'] else -m['line']
                    label = f'{short(side)} ({line:+g})'
                else:
                    label = f'{short(g["away"])}-{short(g["home"])} {side} ({m["line"]:g})'
            else:
                label = side + ' (line unavailable)'
            status = r[pos]
            cells.append((label, 'Pending' if status == '—' else status))
        cells.extend([(str(e['tiebreak']), None), ('Pending' if r['Bonus']=='—' else r['Bonus'], None), (f'{r["Points"]}/12', None)])
        rows.append(cells)
    def wrap(value, width, size):
        result = []
        for line in simpleSplit(str(value), 'Helvetica', size, width):
            while stringWidth(line, 'Helvetica', size) > width:
                n = 1
                while n < len(line) and stringWidth(line[:n+1], 'Helvetica', size) <= width:
                    n += 1
                result.append(line[:n]); line = line[n:]
            result.append(line)
        return result or ['']
    def layout(size):
        leading = size + 2
        prepared = []
        for cells in rows:
            lines = [(wrap(label, w-8, size), status) for (label,status),w in zip(cells,widths)]
            height = max(24, max((len(ls)+(status is not None))*leading+8 for ls,status in lines))
            prepared.append((lines,height))
        return prepared
    size = 9
    while size > 6 and sum(h for _,h in layout(size)) > 650:
        size -= .5
    prepared = layout(size)
    def heading():
        c.setFillColor(colors.HexColor('#17324D')); c.setFont('Helvetica-Bold',17)
        c.drawString(24,760,'Ligday Xmas Bonanza | Selections')
        c.setFont('Helvetica',9); c.setFillColor(colors.black)
        c.drawString(24,744,datetime.now(TZ).strftime('Printed %b %d, %Y %I:%M %p Pacific') + (' | FINAL' if final else ' | Current standings'))
        c.drawString(24,730,'Lock 3 | Parlay legs 1 each + 5 bonus | Other 1 | Maximum 12 | Tie: last game total')
        c.drawString(24,717,'X = no points; Pending = unresolved. Scores reflect the latest saved game results.')
        c.setFillColor(colors.HexColor('#17324D')); c.rect(24,689,sum(widths),20,fill=1,stroke=0)
        c.setFillColor(colors.white); c.setFont('Helvetica-Bold',8)
        x=24
        for w,label in zip(widths,headers):
            c.drawString(x+4,696,label); x+=w
        return 689
    y=heading()
    for i,(cells,height) in enumerate(prepared):
        if y-height < 32:
            c.showPage(); y=heading()
        c.setFillColor(colors.HexColor('#EEF2F6') if i%2==0 else colors.white)
        c.rect(24,y-height,sum(widths),height,fill=1,stroke=0)
        x=24
        for j,((lines,status),w) in enumerate(zip(cells,widths)):
            yy=y-size-4
            c.setFont('Helvetica-Bold' if j in (0,8) else 'Helvetica',size)
            c.setFillColor(colors.black)
            for line in lines:
                c.drawString(x+4,yy,line); yy-=size+2
            if status is not None:
                c.setFont('Helvetica-Bold',size)
                c.setFillColor(colors.HexColor('#B91C1C') if status=='X' else colors.HexColor('#15803D') if status!='Pending' else colors.HexColor('#64748B'))
                c.drawString(x+4,yy,status)
            x+=w
        y-=height
    c.save()
    return buf.getvalue()


def fetch_espn():
    url='https://site.api.espn.com/apis/site/v2/sports/football/nfl/scoreboard'
    events_by_id = {}
    for date in ('20261224', '20261225', '20261226'):
        resp = requests.get(url, params={'dates': date, 'limit': 100}, timeout=15)
        resp.raise_for_status()
        for event in resp.json().get('events', []):
            events_by_id[str(event['id'])] = event
    out=[]
    for event in events_by_id.values():
        comp=event.get('competitions',[{}])[0]
        teams={x.get('homeAway'):x for x in comp.get('competitors',[])}
        status_type=event.get('status',{}).get('type',{})
        status=status_type.get('name','')
        mapped='final' if status_type.get('completed') or status=='STATUS_FINAL' else ('scheduled' if status_type.get('state')=='pre' or status in ('STATUS_SCHEDULED','STATUS_PRE_GAME') else 'live')
        def team(which):
            t=teams.get(which,{})
            return t.get('team',{}).get('displayName',''),int(t['score']) if t.get('score') not in (None,'') else None
        home,hs=team('home'); away,aws=team('away')
        out.append({'espn_id':str(event.get('id')),'home':home,'away':away,'home_score':hs,'away_score':aws,'status':mapped,'kickoff':event.get('date')})
    return sorted([e for e in out if e['kickoff'] and datetime.fromisoformat(e['kickoff'].replace('Z','+00:00')).astimezone(TZ).date().isoformat()in (EARLY_DATE, GAME_DATE)], key=lambda e:e['kickoff'])


def sync_espn(db):
    events=fetch_espn()
    gs=games(db)
    expected=EXPECTED
    matched={slot:next((e for e in events if (e['away'],e['home'])==pair),None) for slot,pair in expected.items()}
    if any(e is None for e in matched.values()):
        raise ValueError('Expected the four December 24–25 NFL games. No changes saved.')
    for g in gs:
        e=matched[g['slot']]
        if g['espn_id'] and g['espn_id']!=e['espn_id']:
            raise ValueError('Stored game ID does not match ESPN schedule.')
    for g in gs:
        e=matched[g['slot']]
        db.execute('UPDATE games SET espn_id=?,away=?,home=?,away_score=?,home_score=?,status=?,kickoff=? WHERE slot=?',(e['espn_id'],e['away'],e['home'],e['away_score'],e['home_score'],e['status'],e['kickoff'],g['slot']))
    return len(events)


def started(g):
    if g['status']!='scheduled': return True
    if g['slot']==4:
        cutoff=EARLY_DEADLINE
        if g['kickoff']:
            cutoff=min(cutoff, datetime.fromisoformat(g['kickoff'].replace('Z','+00:00')))
        return datetime.now(TZ)>=cutoff
    return bool(g['kickoff'] and datetime.now(TZ)>=datetime.fromisoformat(g['kickoff'].replace('Z','+00:00')))


def available_markets(gs):
    return markets([g for g in gs if not started(g)])


def is_open(db):
    if setting(db,'published')!='true' or setting(db,'picks_revealed')=='true':return False
    try: return datetime.now(TZ)<min(datetime.fromisoformat(setting(db,'deadline')).replace(tzinfo=TZ),LATE_DEADLINE)
    except: return False



def admin_late_log(db):
    raw=setting(db,'admin_late_entries')
    log=json.loads(raw) if raw else []
    if not isinstance(log,list) or any(not isinstance(e,dict) or not isinstance(e.get('name'),str) or not isinstance(e.get('at'),str) for e in log):
        raise ValueError('Late-entry audit log is invalid. No late entries can be accepted.')
    return log


def admin_late_options(db):
    # Keep public deadlines and publication unchanged. No Christmas Eve wagers.
    now=datetime.now(TZ)
    if setting(db,'published')!='true':
        return {},'Betting lines must already be locked.'
    try:
        deadline=min(datetime.fromisoformat(setting(db,'deadline')).replace(tzinfo=TZ),LATE_DEADLINE)
    except ValueError:
        return {},'Invalid entry deadline.'
    if now.date().isoformat()!=GAME_DATE or now<deadline:
        return {},'Available only after the Christmas Day entry deadline.'
    day_games=[g for g in games(db) if g['slot'] in (1,2,3)]
    if len(day_games)!=3 or any(not g['espn_id'] or not g['kickoff'] or g['total_line'] is None or g['total_line']<=0 for g in day_games):
        return {},'Christmas Day schedule and betting lines must be complete.'
    # Explicit administrator exception: Christmas Day markets remain eligible
    # even after kickoff or a final result. Public entry rules are unchanged.
    eligible=markets(day_games)
    if len(eligible)!=6:
        return {},'All six Christmas Day markets must be configured.'
    if len(admin_late_log(db))>=ADMIN_LATE_LIMIT:
        return {},'Both administrator late-entry exceptions have been used.'
    return eligible,''


def save_admin_late_entry(db, admin, name, picks, tiebreak, confirmed):
    if not admin:
        raise ValueError('Administrator access required.')
    if not confirmed:
        raise ValueError('Confirm the late-entry exception before submitting.')
    clean=name.strip()
    if not clean or len(clean)>60:
        raise ValueError('Enter a participant name (up to 60 characters).')
    if type(tiebreak) is not int or not 0<=tiebreak<=200:
        raise ValueError('Enter a valid tiebreaker from 0 to 200.')
    # Serialize concurrent late submissions and save entry + audit together.
    with (db.conn.transaction() if db.pg else db.conn):
        cur=db.conn.cursor()
        try:
            if db.pg:
                cur.execute('LOCK TABLE settings, games, entries IN SHARE ROW EXCLUSIVE MODE')
            else:
                cur.execute('BEGIN IMMEDIATE')
            eligible,reason=admin_late_options(db)
            if reason:
                raise ValueError(reason)
            if len(picks)!=5 or len({p.get('market') for p in picks})!=5 or any(p.get('market') not in eligible or p.get('side') not in eligible[p['market']]['sides'] for p in picks):
                raise ValueError('Select five different Christmas Day markets and a valid pick for each.')
            if db.rows('SELECT name FROM entries WHERE lower(name)=lower(?)',(clean,)):
                raise ValueError('This participant already has an entry. Existing entries cannot be replaced.')
            # Recheck the date, locked lines and remaining exceptions before writing.
            _,reason=admin_late_options(db)
            if reason:
                raise ValueError(reason)
            log=admin_late_log(db)
            stamp=datetime.now(timezone.utc).isoformat()
            q='INSERT INTO entries(name,picks,tiebreak,created_at) VALUES(?,?,?,?)'
            cur.execute(q.replace('?', '%s') if db.pg else q,(clean,json.dumps(picks),tiebreak,stamp))
            log.append({'name':clean,'at':stamp})
            q='INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value'
            cur.execute(q.replace('?', '%s') if db.pg else q,('admin_late_entries',json.dumps(log)))
        finally:
            cur.close()


def render_admin_late_entry(db, admin):
    if not admin:
        return
    st.subheader('Add late participant entry (admin only)')
    notice=st.session_state.pop('admin_late_notice',None)
    if notice:
        st.success(notice)
    try:
        log=admin_late_log(db)
        eligible,reason=admin_late_options(db)
    except (ValueError,TypeError):
        st.error('The late-entry settings could not be verified. Late submissions are disabled.')
        return
    st.caption(f'{len(log)} of {ADMIN_LATE_LIMIT} exceptions used. Public submissions remain closed. Christmas Day picks only. The administrator can submit these entries even after kickoff, during Christmas Day.')
    if reason:
        st.info(reason)
        return
    if any(started(g) for g in games(db) if g['slot'] in (1,2,3)):
        st.warning('A Christmas Day game has already started. This administrator exception can include games in progress or already completed. Confirm the group approves the late entry.')
    if setting(db,'picks_revealed')=='true':
        st.warning('The other picks have already been published. Only use this exception with the pool’s approval; late entries will be public immediately.')
    generation=len(log)
    name=st.text_input('Late participant name',max_chars=60,key=f'late_name_{generation}')
    used=set()
    picks=[]
    for i,pos in enumerate(POSITIONS):
        st.markdown(f'**{pos}**')
        wager_col,pick_col=st.columns([4,1.5],gap='small')
        with wager_col:
            mk=st.selectbox('Wager',['']+[k for k in eligible if k not in used],format_func=lambda k:eligible[k]['label'] if k else '— Blank —',key=f'late_market_{generation}_{i}')
            if mk:
                st.caption(eligible[mk]['label'])
                used.add(mk)
        with pick_col:
            side=st.selectbox('Pick',['']+eligible[mk]['sides'] if mk else [''],key=f'late_side_{generation}_{i}_{mk}')
        picks.append({'market':mk,'side':side})
    tb=st.number_input('Tiebreak — combined final score of Rams @ Seahawks',min_value=0,max_value=200,value=45,step=1,key=f'late_tb_{generation}')
    confirmed=st.checkbox('I confirm the group has authorized this exception and I am entering the participant’s own selections.',key=f'late_confirm_{generation}')
    if st.button('Submit late participant entry',type='primary',disabled=not confirmed,key=f'late_submit_{generation}'):
        try:
            save_admin_late_entry(db,admin,name,picks,int(tb),confirmed)
            st.session_state['admin_late_notice']=f'Late entry saved for {name.strip()}.'
            st.rerun()
        except ValueError as exc:
            st.error(str(exc))
        except Exception:
            st.error('The late entry could not be saved. Refresh and check the participant list before retrying.')


def render_admin_late_notices(db):
    try:
        log=admin_late_log(db)
    except (ValueError,TypeError):
        return
    if log:
        st.caption('Administrator-approved late entries (actual submission times):')
        for entry in log:
            try:
                stamp=datetime.fromisoformat(entry['at']).astimezone(TZ).strftime('%b %d, %I:%M:%S %p Pacific')
            except ValueError:
                stamp=entry['at']
            st.text(f"{entry['name']} — {stamp}")


def entry_can_be_deleted(db, entry):
    if not is_open(db) or datetime.now(TZ)>=LATE_DEADLINE:
        return False
    current={str(g['slot']):g for g in games(db)}
    return all(p['market'].split(':')[0] in current and not started(current[p['market'].split(':')[0]]) for p in entry['picks'])


def corrections_allowed(db):
    # No correction is permitted once any picks can be publicly revealed.
    gs=games(db)
    return (
        is_open(db)
        and datetime.now(TZ)<EARLY_DEADLINE
        and len(gs)==4
        and all(g['espn_id'] and not started(g) for g in gs)
        and len(markets(gs))==8
    )


def line_corrections(db):
    value=setting(db,'line_corrections')
    return json.loads(value) if value else []


def correct_locked_line(db, market_key, displayed_old, new_line, reason):
    import math
    if not reason.strip():
        raise ValueError('Enter a reason for the correction.')
    if not math.isfinite(float(new_line)):
        raise ValueError('Enter a finite numeric line.')
    if market_key not in {f'{slot}:{kind}' for slot in EXPECTED for kind in MARKETS}:
        raise ValueError('Choose one valid betting market.')
    slot,kind=market_key.split(':')
    col='spread_home' if kind=='spread' else 'total_line'
    new_line=float(new_line)
    if kind=='total' and new_line<=0:
        raise ValueError('Over/under must be positive.')
    # Keep the lock ON: update the single selected line and its public
    # correction record together, without changing entries or revealing picks.
    with (db.conn.transaction() if db.pg else db.conn):
        cur=db.conn.cursor()
        try:
            if db.pg:
                cur.execute('LOCK TABLE settings, games IN SHARE ROW EXCLUSIVE MODE')
            else:
                cur.execute('BEGIN IMMEDIATE')
            if not corrections_allowed(db):
                raise ValueError('Corrections close before the first kickoff or publication of picks.')
            market=markets(games(db)).get(market_key)
            if market is None or float(market['line'])!=float(displayed_old):
                raise ValueError('The displayed line changed. Refresh and try again.')
            old=float(market['line'])
            if new_line==old:
                raise ValueError('The new line must differ from the current line.')
            g=market['game']
            log=line_corrections(db)
            log.append({'market':market_key,'matchup':f"{g['away']} @ {g['home']}",
                        'label':f"{g['home']} spread" if kind=='spread' else 'Over/under',
                        'old':old,'new':new_line,'reason':reason.strip(),
                        'at':datetime.now(TZ).isoformat(timespec='seconds')})
            q=f'UPDATE games SET {col}=? WHERE slot=?'
            cur.execute(q.replace('?', '%s') if db.pg else q,(new_line,int(slot)))
            q="INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value"
            cur.execute(q.replace('?', '%s') if db.pg else q,('line_corrections',json.dumps(log)))
        finally:
            cur.close()


def render_line_correction_notices(db):
    for event in reversed(line_corrections(db)):
        fmt='+g' if event['market'].endswith(':spread') else 'g'
        stamp=datetime.fromisoformat(event['at']).astimezone(TZ).strftime('%b %d, %I:%M %p Pacific')
        st.warning(
            f"**Betting line correction — {event['matchup']}**  \n"
            f"{event['label']}: {format(event['old'],fmt)} → {format(event['new'],fmt)}. "
            f"{event['reason']} ({stamp}). Existing picks use the corrected line. "
            "If you submitted before the correction and want to change your entry, "
            "contact the administrator for removal and resubmission before your deadline."
        )


def render_line_correction_admin(db, ms):
    if st.session_state.get('line_correction_notice'):
        st.success(st.session_state.pop('line_correction_notice'))
    with st.expander('Correct a locked betting line (administrator only)',expanded=False):
        st.caption('For genuine data-entry mistakes only. Existing entries remain intact, their picks will be scored with the corrected line, and the correction is posted for every participant to see. No picks are revealed.')
        if not corrections_allowed(db):
            st.info('Corrections are only available before the first game starts, before picks are published, and while submissions are open.')
            return
        market_key=st.selectbox('Which betting line needs correction?',list(ms),format_func=lambda k:ms[k]['label'],key='correction_market')
        market=ms[market_key]
        old=float(market['line'])
        is_spread=market['kind']=='spread'
        label=f"Correct {market['game']['home']} point spread (negative if favored)" if is_spread else 'Correct over/under total'
        with st.form(f'correct_locked_{market_key}_{old}'):
            st.caption(f"Current locked line: {old:+g}" if is_spread else f"Current locked total: {old:g}")
            new=st.number_input(label,value=old,step=0.1,format='%.2f')
            reason=st.text_input('Reason for correction',value='Correcting a data-entry mistake',max_chars=240)
            confirmed=st.checkbox('I confirm this is a data-entry correction and will notify all existing participants and offer them the chance to resubmit.')
            if st.form_submit_button('Save corrected line (keep all lines locked)'):
                if not confirmed:
                    st.error('Please confirm before saving.')
                else:
                    try:
                        correct_locked_line(db,market_key,old,new,reason)
                        st.session_state['line_correction_notice']='Line corrected and locked. Existing entries and comments were retained. Notify everyone who already submitted.'
                        st.rerun()
                    except Exception as exc:
                        st.error(f'Correction not saved: {exc}')


def restore_backup(db,b):
    if b.get('version')!=2 or b.get('pool')!=POOL_ID:raise ValueError('Only a 2026 Xmas competition backup can be restored here. Use Chat History to import Thanksgiving comments.')
    settings={r['key']:r['value'] for r in b['settings']}
    if settings.get('picks_revealed')!='true' or settings.get('published')!='true':raise ValueError('Expected a published competition backup')
    datetime.fromisoformat(settings['deadline'])
    gs=b['games']; es=b['entries']
    if sorted(g['slot'] for g in gs)!=[1,2,3,4] or len({g['espn_id'] for g in gs})!=4:raise ValueError('Invalid games')
    ms=markets(gs)
    if len(ms)!=8:raise ValueError('Missing markets')
    if any((g['away'],g['home'])!=EXPECTED[g['slot']] for g in gs):raise ValueError('Backup contains different games.')
    names=set()
    for e in es:
        name=e['name'].strip().lower(); picks=json.loads(e['picks'])
        if not name or name in names or len(picks)!=5 or len({p['market'] for p in picks})!=5 or any(p['market'] not in ms or p['side'] not in ms[p['market']]['sides'] for p in picks) or not isinstance(e['tiebreak'],int) or not 0<=e['tiebreak']<=200:raise ValueError('Invalid entry')
        names.add(name)
    existing_late=admin_late_log(db)
    restored_late=json.loads(settings.get('admin_late_entries','[]'))
    if not isinstance(restored_late,list) or len(restored_late)>ADMIN_LATE_LIMIT or any(event not in restored_late for event in existing_late) or any(not isinstance(event,dict) or not isinstance(event.get('name'),str) or not isinstance(event.get('at'),str) or event['name'].strip().lower() not in names for event in restored_late):
        raise ValueError('Backup cannot remove or invalidate recorded late entries.')
    current=games(db)
    if setting(db,'published')=='true' and any(tuple(g[k] for k in ('espn_id','spread_home','total_line'))!=tuple(h[k] for k in ('espn_id','spread_home','total_line')) for g,h in zip(sorted(current,key=lambda g:g['slot']),sorted(gs,key=lambda g:g['slot']))):raise ValueError('Backup cannot change locked betting lines')
    cols={'settings':['key','value'],'games':['slot','espn_id','away','home','spread_home','total_line','away_score','home_score','status','kickoff'],'entries':['name','picks','tiebreak','created_at']}
    c=db.conn.cursor()
    try:
        c.execute('BEGIN IMMEDIATE' if not db.pg else 'BEGIN')
        for table in cols:
            c.execute('DELETE FROM '+table)
            fields=cols[table]; q='INSERT INTO '+table+' ('+','.join(fields)+') VALUES ('+','.join(['%s' if db.pg else '?']*len(fields))+')'
            for row in b[table]:c.execute(q,tuple(row[k] for k in fields))
        c.execute('COMMIT')
    except Exception:
        c.execute('ROLLBACK');raise
    finally:c.close()


CHAT_COLUMNS = {
    'comments': ('id','name','message','photo','created_at'),
    'comment_replies': ('id','parent_id','name','message','photo','created_at'),
    'comment_polls': ('post_id','options'),
    'poll_votes': ('post_id','voter_key','name','choice','created_at'),
    'photo_reactions': ('photo_id','reactor','reaction'),
}


def chat_backup(db):
    return {'chat_version': 1, **{table:db.rows('SELECT * FROM '+table) for table in CHAT_COLUMNS}}


def legacy_chat_backup(comments, replies, polls, reactions):
    if not isinstance(polls, dict) or 'polls' not in polls or 'votes' not in polls:
        raise ValueError('The polls file must contain both polls and votes.')
    return {'chat_version':1,'comments':comments,'comment_replies':replies,
            'comment_polls':polls['polls'],'poll_votes':polls['votes'],'photo_reactions':reactions}


def import_chat(db, backup):
    """Atomically merge only comments and their dependent data; never pool data."""
    import hashlib
    if not isinstance(backup,dict) or backup.get('chat_version')!=1:
        raise ValueError('Unrecognized chat backup format.')
    for table, columns in CHAT_COLUMNS.items():
        rows=backup.get(table)
        if not isinstance(rows,list):
            raise ValueError(f'Missing or invalid {table} list.')
        for row in rows:
            if not isinstance(row,dict) or any(c not in row for c in columns):
                raise ValueError(f'Invalid row in {table}.')
            for c in columns:
                if c=='choice':
                    if type(row[c]) is not int or row[c]<0:
                        raise ValueError('Invalid vote choice.')
                elif not isinstance(row[c],str):
                    raise ValueError(f'Expected text in {table}.{c}.')
            if 'created_at' in row:
                datetime.fromisoformat(row['created_at'])
            if table=='comment_polls':
                opts=json.loads(row['options'])
                if not isinstance(opts,list) or len(opts)<2 or any(not isinstance(o,str) or not o.strip() for o in opts):
                    raise ValueError('Invalid poll options.')
    counts={}
    stale=0
    with (db.conn.transaction() if db.pg else db.conn):
        cur=db.conn.cursor()
        try:
            for table, columns in CHAT_COLUMNS.items():
                q='INSERT INTO '+table+' ('+','.join(columns)+') VALUES ('+','.join(['%s' if db.pg else '?']*len(columns))+') ON CONFLICT DO NOTHING'
                count=0
                for row in backup[table]:
                    if table=='comment_replies' and not db.rows('SELECT id FROM comments WHERE id=?',(row['parent_id'],)):
                        raise ValueError('A reply references a missing post. Export all four chat backups again.')
                    if table=='poll_votes':
                        poll=db.rows('SELECT options FROM comment_polls WHERE post_id=?',(row['post_id'],))
                        if not poll or row['choice']>=len(json.loads(poll[0]['options'])):
                            raise ValueError('A vote references a missing poll or invalid option.')
                    if table=='photo_reactions':
                        # Only attach a reaction to the exact original photo.
                        parts=row['photo_id'].split(':')
                        if len(parts)!=3 or parts[0] not in ('post','reply'):
                            raise ValueError('Invalid photo reaction identifier.')
                        parent_table='comments' if parts[0]=='post' else 'comment_replies'
                        media=db.rows('SELECT photo FROM '+parent_table+' WHERE id=?',(parts[1],))
                        if not media or not any(hashlib.sha256(blob.encode()).hexdigest()==parts[2] for blob in media_items(media[0]['photo']) if not blob.startswith(VIDEO_PREFIX)):
                            stale+=1
                            continue
                    cur.execute(q,tuple(row[c] for c in columns))
                    count+=max(cur.rowcount,0)
                counts[table]=count
        finally:
            cur.close()
    return counts,stale


def chat_history_admin(db):
    st.subheader('Chat History — Keep the Thanksgiving conversation')
    st.caption('Bring over existing comments, replies, photos, videos, polls, votes and reactions. Importing never changes games, betting lines, entries or pool settings. Existing posts are preserved; re-importing the same backups will not duplicate them.')
    if 'chat_import_notice' in st.session_state:
        st.success(st.session_state.pop('chat_import_notice'))
    st.download_button('Export complete chat history',json.dumps(chat_backup(db),ensure_ascii=False),
                       file_name='xmas_chat_history.json',mime='application/json',key='export_all_chat')
    mode=st.radio('Chat backup format',['Thanksgiving — four separate backups','Xmas — complete chat history'],key='chat_import_mode')
    uploads=[]
    if mode.startswith('Thanksgiving'):
        for label,key in [('Comments (turkey_comments.json)','comments'),('Replies (turkey_replies.json)','replies'),('Polls and votes (turkey_polls.json)','polls'),('Photo reactions (turkey_reactions.json)','reactions')]:
            uploads.append(st.file_uploader(label,type=['json'],key='chat_import_'+key))
    else:
        uploads=[st.file_uploader('Complete chat history (JSON)',type=['json'],key='chat_import_combined')]
    confirm=st.checkbox('I confirm that the old posts should be included in this Xmas app for all viewers.',key='chat_import_confirm')
    if st.button('Import chat history',disabled=not all(uploads) or not confirm,key='chat_history_import'):
        try:
            payload=[json.loads(f.getvalue()) for f in uploads]
            data=legacy_chat_backup(*payload) if len(payload)==4 else payload[0]
            added,stale=import_chat(db,data)
            notice='Chat imported: '+', '.join(f'{n} {t.replace("comment_","").replace("_"," ")} added' for t,n in added.items())+'. Existing IDs were kept.'
            if stale: notice+=f' {stale} reactions to missing or replaced photos were skipped.'
            st.session_state['chat_import_notice']=notice
            st.rerun()
        except Exception as exc:
            st.error(f'Chat import failed. No changes saved: {exc}')


def app():
    db=DB(); init(db); gs=games(db)
    if any(not g['espn_id'] for g in gs):
        try: sync_espn(db)
        except Exception as exc: st.warning(f'Automatic ESPN schedule loading failed: {exc}. Use Refresh ESPN in Admin to retry.')
        gs=games(db)
    ms=markets(gs)
    st.title('🎄 Ligday Xmas Bonanza')
    st.caption('Christmas Football Pool • December 24–25, 2026 • All Times Pacific, Cause West Coast Rules')
    sayings, photos = st.columns([1, 2], gap="medium")
    with sayings:
        st.markdown("**LFG, who wants to press?**")
        st.markdown('"Never go full retard", Papa.')
        st.markdown("**$25 entry, winner take all.**")
        st.markdown("Who wants another Crazy Larry?")
        st.markdown("Can't beat fun!")
    with photos:
        # Four numbered header photos next to app.py in the GitHub repository.
        # Match JPG/JPEG extensions regardless of capitalization.
        photo_root = Path(__file__).resolve().parent
        photo_files = {p.name.casefold(): p for p in photo_root.iterdir() if p.is_file()}
        photo_cols = st.columns(4, gap="small")
        for i, col in enumerate(photo_cols, 1):
            photo = photo_files.get(f"{i}.jpg") or photo_files.get(f"{i}.jpeg")
            if photo is not None:
                col.image(str(photo), use_container_width=True)
    st.warning('RULES: Submit all five picks and your tiebreaker together. If any pick includes the Christmas Eve game, your entire entry must be submitted before Thursday, December 24 at 5:15 PM Pacific. Otherwise, submit by the posted Christmas Day deadline (no later than Friday, December 25 at 9 AM Pacific). Submitted picks cannot be edited directly. Contact the administrator for removal and resubmission before your applicable deadline. Only Christmas Eve picks are revealed at Christmas Eve kickoff; Christmas Day picks remain hidden until publication.')
    st.caption('Administrator exception: up to two authorized late entries may be recorded during Christmas Day after the regular deadline, including after kickoff. These entries are identified on the leaderboard.')
    render_line_correction_notices(db)
    admin_password=secret('ADMIN_PASSWORD')
    with st.sidebar:
        st.header('Administration')
        password=st.text_input('Admin password',type='password')
        admin=bool(admin_password and hmac.compare_digest(password,admin_password))
        if not admin_password:st.warning('Set ADMIN_PASSWORD in secrets or environment.')
        if admin:st.success('Admin access')
        if not DB_URL:st.warning('SQLite testing mode. Use a separate XMAS_DATABASE_URL for persistent public hosting.')
    video_col, _ = st.columns([1, 1])
    with video_col:
        st.video("https://www.youtube.com/watch?v=1Y3FzVQi-R8", autoplay=True, loop=True, muted=True)
    comment_count=db.rows("SELECT COUNT(*) AS n FROM comments")[0]["n"] + db.rows("SELECT COUNT(*) AS n FROM comment_replies")[0]["n"]
    tabs=st.tabs(['Make Picks','Leaderboard','What-If','Games & Results','Admin', "Print Everyone's Selections", f"Comments 💬 {comment_count}"])
    with tabs[0]:
        # Rotate widget identities after a successful save to force fresh frontend values.
        if st.session_state.pop('entry_reset_pending', False):
            st.session_state['entry_form_generation'] = st.session_state.get('entry_form_generation', 0) + 1
        # Reset a form that was opened before a line correction, so the user
        # must review the corrected lines rather than submit stale selections.
        revision=setting(db,'line_corrections')
        previous_revision=st.session_state.get('entry_line_revision',revision)
        if previous_revision!=revision:
            st.session_state['entry_form_generation']=st.session_state.get('entry_form_generation',0)+1
            st.warning('A line was corrected while this page was open. Please review the new lines and enter your picks again.')
        st.session_state['entry_line_revision']=revision
        generation = st.session_state.get('entry_form_generation', 0)
        confirmation = st.session_state.pop('entry_confirmation', None)
        st.subheader('Submit your five picks')
        st.markdown('**Rules & Scoring:** Select five bets consisting of one Lock, three Parlay picks, and one Other pick. A correct Lock earns 3 points, each correct Parlay pick earns 1 point, and a correct Other pick earns 1 point. Correctly picking all three Parlay legs earns an additional 5 bonus points, for a maximum possible overall score of 12 points. The participant with the highest score wins the entire pot. In the event of a tie, the participant closest to predicting the combined final score of the last game wins.')
        st.write('Each of the eight markets may be used only once. No repeats.')
        st.caption(f'Christmas Day entry deadline (Pacific): {setting(db, 'deadline').replace('T', ' ')}')
        st.info('If you need to change your selections before the submission deadline, contact the competition administrator to have your original entry removed.')
        if not is_open(db):
            st.info('Entries are not currently open. The administrator must publish the lines, or the submission deadline has passed.')
        elif len(ms)!=8:
            st.warning('All eight markets must be configured first.')
        else:
            eligible=available_markets(gs)
            if len(eligible)<8: st.info('Christmas Eve markets are closed. New entries must contain five Christmas Day picks and a tiebreaker.')
            else: st.info('Selecting either Christmas Eve market requires submitting your entire five-pick entry and tiebreaker before Christmas Eve kickoff.')
            name=st.text_input('Your name',max_chars=60,key=f'entry_name_{generation}')
            picks=[]
            used=set()
            # Use one row per wager, with extra room for the full matchup and line.
            # Dropdown menus render outside the columns, so allow long option labels
            # to wrap instead of being cut off.
            st.markdown(
                '''<style>
                [role="listbox"] [role="option"],
                [role="listbox"] [role="option"] * {
                    white-space: normal !important;
                    overflow-wrap: anywhere !important;
                    text-overflow: clip !important;
                }
                [role="listbox"] [role="option"] {
                    height: auto !important;
                    min-height: 42px;
                }
                @media (max-width: 1000px) {
                    .st-key-xmas_pick_rows [data-testid="stHorizontalBlock"] {
                        flex-wrap: wrap !important;
                    }
                    .st-key-xmas_pick_rows [data-testid="stColumn"] {
                        flex: 1 1 100% !important;
                        width: 100% !important;
                        min-width: 0 !important;
                    }
                }
                </style>''',
                unsafe_allow_html=True,
            )
            with st.container(key="xmas_pick_rows"):
                for i,pos in enumerate(POSITIONS):
                    st.markdown(f'**{pos}**')
                    wager_col, pick_col = st.columns([4, 1.5], gap="small")
                    allowed=['']+[key for key in eligible if key not in used]
                    with wager_col:
                        mk=st.selectbox('Wager',allowed,format_func=lambda x:ms[x]['label'] if x else '— Blank —',key=f'm_{generation}_{i}')
                        # Show the complete selected line even in a narrow window.
                        if mk:
                            st.caption(ms[mk]['label'])
                    if mk:used.add(mk)
                    with pick_col:
                        side=st.selectbox('Pick',['']+ms[mk]['sides'] if mk else [''],key=f's_{generation}_{i}')
                    picks.append({'market':mk,'side':side})
            tb=st.number_input(f'Tiebreak: combined final score of the last Christmas Day game ({next(g for g in gs if g["slot"]==3)["away"]} @ {next(g for g in gs if g["slot"]==3)["home"]})',min_value=0,max_value=200,value=45,step=1,key=f'entry_tiebreak_{generation}')
            if st.button('Submit my picks',type='primary'):
                clean=name.strip()
                selected=[p['market'] for p in picks]
                if not clean:st.error('Enter your name.')
                elif len(set(selected))!=5 or not all(p['market'] and p['side'] for p in picks):st.error('Choose five different markets and a side for each. No duplicates or blanks.')
                elif db.rows('SELECT name FROM entries WHERE lower(name)=lower(?)',(clean,)):st.error('This name already has an entry. Contact the administrator if you need to resubmit before your deadline.')
                elif any(p['market'].startswith('4:') for p in picks) and started(next(g for g in games(db) if g['slot']==4)):st.error('Christmas Eve deadline passed. Your entire entry must use Christmas Day markets only.')
                elif any(p['market'] not in available_markets(games(db)) or p['side'] not in ms[p['market']]['sides'] for p in picks):st.error('A selected market has closed. Choose only upcoming games.')
                elif not is_open(db):st.error('Submissions are closed.')
                elif setting(db,'line_corrections')!=revision:st.warning('A betting line changed. Please review the updated board.');st.rerun()
                else:
                    db.execute('INSERT INTO entries(name,picks,tiebreak,created_at) VALUES(?,?,?,?)',(clean,json.dumps(picks),int(tb),datetime.now(timezone.utc).isoformat()))
                    st.session_state['entry_confirmation'] = f'Picks saved for {clean}. Good luck!'
                    st.session_state['entry_reset_pending'] = True
                    st.rerun()
        if confirmation:
            st.success(confirmation)
    es=load_entries(db)
    with tabs[1]:
        st.subheader('Live leaderboard')
        render_admin_late_notices(db)
        if setting(db,'picks_revealed')!='true':
            st.info('Christmas Day picks and tiebreakers remain hidden until the administrator publishes them.')
            if started(next(g for g in gs if g['slot']==4)) and len(ms)==8:
                partial=[]
                for e in es:
                    row={'Name':e['name']}
                    points=0
                    for i,(pos,p) in enumerate(zip(POSITIONS,e['picks'])):
                        if not p['market'].startswith('4:'): continue
                        m=ms[p['market']]; r=outcome(m,p['side']); earned=(3 if i==0 else 1) if r=='W' else 0; points+=earned
                        row[pos]=f"{compact_pick_label(m,p['side'])} | {earned if r=='W' else 'X' if r in ('L','P') else '—'}"
                    row['Christmas Eve points']=points
                    if any(p['market'].startswith('4:') for p in e['picks']): partial.append(row)
                st.subheader('Christmas Eve selections and points')
                if partial:
                    import pandas as pd
                    ordered_columns=['Name', *POSITIONS, 'Christmas Eve points']
                    frame=pd.DataFrame(sorted(partial,key=lambda r:-r['Christmas Eve points'])).reindex(columns=ordered_columns).fillna('—')
                    render_compact_leaderboard(frame)
                else: st.info('No Christmas Eve selections were submitted.')
                st.caption('Only Christmas Eve selections are shown. Parlay bonus and tiebreakers remain hidden.')
            st.subheader('Participants who have submitted')
            st.write(f'{len(es)} completed entries')
            if st.button('Refresh participant list'):
                st.rerun()
            if es:
                names=sorted((e['name'] for e in es),key=str.casefold)
                st.dataframe([{'Participant':name,'Status':'Submitted'} for name in names],hide_index=True,use_container_width=True,row_height=30,height=leaderboard_height(len(names)))
            else:
                st.info('No participants have submitted picks yet.')
            st.caption('Christmas Day selections and tiebreakers remain private until publication.')
        elif not es:st.info('No entries yet.')
        else:
            board=scoreboard(gs,es,ms)
            by_name={e['name']:e for e in es}
            rows=[]
            for r in board:
                row={'Rank':r['Rank'],'Name':r['Name']}
                for pos,p in zip(POSITIONS,by_name[r['Name']]['picks']):
                    m=ms[p['market']]; side=p['side']
                    row[pos]=f'{compact_pick_label(m,side)} | {r[pos]}'
                    if pos=='Parlay 3':row['Bonus']=r['Bonus']
                row.update({'Points':r['Points'],'Tiebreak pick':r['Tiebreak pick'],'Tiebreak distance':r['Tiebreak distance']})
                rows.append(row)
            import pandas as pd
            render_compact_leaderboard(pd.DataFrame(rows))
            st.caption('Parlay: one point per correct leg plus five bonus points for all three (eight total).')
    with tabs[2]:
        st.subheader('What-If: projected standings')
        if setting(db,'picks_revealed')!='true':st.info('Available once the administrator publishes all picks.')
        else:
            hypothetical={}
            for g in gs:
                if not g['home'] or not g['away']:continue
                st.markdown(f'**{g["away"]} @ {g["home"]}** — {g["status"].upper()}')
                for kind in MARKETS:
                    key=f'{g["slot"]}:{kind}'
                    m=ms.get(key)
                    if not m:continue
                    already_settled=g['status']=='final' or (kind=='total' and g['away_score'] is not None and g['home_score'] is not None and g['away_score']+g['home_score']>m['line'])
                    options=['Unresolved']+m['sides']
                    hypothetical[key]=st.selectbox(m['label'],options,key=f'what_{key}',disabled=already_settled,help='Disabled: actual outcome already settled' if already_settled else None)
            if es:
                board=scoreboard(gs,es,ms,hypothetical)
                st.dataframe([{k:v for k,v in r.items() if k!='Tiebreak distance'} for r in board],hide_index=True,use_container_width=True)
                st.caption('Unresolved bets earn no projected points until a scenario is selected. Parlay bonus applies only if all three legs win. Final-game tiebreakers use the real total.')
    with tabs[3]:
        st.subheader('Game scores and locked betting lines')
        for g in gs:
            st.markdown(f'**{ "Christmas Eve" if g["slot"]==4 else "Christmas Day game "+str(g["slot"])}: {g["away"] or "TBD"} @ {g["home"] or "TBD"}**')
            if g['kickoff']: st.caption(datetime.fromisoformat(g['kickoff'].replace('Z','+00:00')).astimezone(TZ).strftime('%a %b %d • %I:%M %p Pacific'))
            st.write(f'Status: {g["status"].upper()} | Score: {g["away_score"] if g["away_score"] is not None else "—"}–{g["home_score"] if g["home_score"] is not None else "—"} | Home spread: {g["spread_home"] if g["spread_home"] is not None else "TBD"} | O/U: {g["total_line"] if g["total_line"] is not None else "TBD"}')
        st.caption('An administrator must click Refresh ESPN scores to fetch the latest scores.')
    with tabs[4]:
        if not admin:
            st.info('Administrator access required. Enter your password in the sidebar.')
        else:
            st.subheader('Configure pool')
            deadline=st.text_input('Entry deadline (Pacific, YYYY-MM-DDTHH:MM)',setting(db,'deadline'))
            locked=setting(db,'published')=='true'
            published=st.checkbox('Publish & lock betting lines permanently',value=locked,disabled=locked)
            if locked: st.info('Betting lines are locked. ESPN refresh updates scores only.')
            if st.button('Save pool settings'):
                try:
                    parsed=datetime.fromisoformat(deadline)
                    if parsed.tzinfo is not None or parsed.replace(tzinfo=TZ)>LATE_DEADLINE:
                        raise ValueError('Deadline must be Pacific local time, no later than December 25 at 9 AM.')
                    if published and not locked and not all(g['away'] and g['home'] and g['spread_home'] is not None and g['total_line'] is not None and g['total_line']>0 for g in gs):
                        st.error('Configure all four games before publishing.')
                    else:
                        set_setting(db,'deadline',deadline);set_setting(db,'published',str(locked or published).lower());st.success('Settings saved.');st.rerun()
                except ValueError as exc:st.error(f'Invalid deadline: {exc}')
            if es:st.warning('Entries already exist. Only correct a genuine data-entry mistake and give all existing entrants a chance to resubmit.')
            for g in gs:
                with st.expander(f'{ "Christmas Eve" if g["slot"]==4 else "Christmas Day game "+str(g["slot"])} — {g["away"] or "TBD"} @ {g["home"] or "TBD"}',expanded=True):
                    if g['kickoff']:
                        st.caption(datetime.fromisoformat(g['kickoff'].replace('Z','+00:00')).astimezone(TZ).strftime('%I:%M %p Pacific'))
                    with st.form(f'game_{g["slot"]}'):
                        spread=st.number_input(f'{g["home"]} point spread (negative if favored)',value=float(g['spread_home'] or 0),step=0.5,key=f'spread{g["slot"]}',disabled=locked)
                        total=st.number_input('Over/Under total',value=float(g['total_line'] or 0),step=0.5,key=f'total{g["slot"]}',disabled=locked)
                        if st.form_submit_button('Save betting lines',disabled=(locked) or not g['espn_id'] or started(g)):
                            if started(g):st.error('Game has started.')
                            elif setting(db,'published')=='true':st.error('Betting lines are locked.')
                            elif total<=0:st.error('Enter a positive O/U total.')
                            else:
                                db.execute('UPDATE games SET spread_home=?,total_line=? WHERE slot=?',(spread,total,g['slot']))
                                st.success('Lines saved.');st.rerun()
            if locked:
                render_line_correction_admin(db,ms)
            if st.button('🔄 Refresh ESPN schedule and scores',type='primary'):
                try:
                    sync_espn(db);st.rerun()
                except Exception as exc:st.error(f'ESPN refresh failed: {exc}')
            st.subheader('Manage entries')
            st.caption('Administrator only: remove an entry before its applicable deadline so the participant can resubmit. Picks remain private.')
            if st.session_state.get('entry_deleted_notice'):
                st.success(st.session_state.pop('entry_deleted_notice'))
            removable={e['name']:e for e in load_entries(db) if entry_can_be_deleted(db,e)}
            if not removable:
                st.info('No entries are currently eligible for deletion.')
            else:
                with st.form('delete_participant_entry'):
                    target=st.selectbox('Participant to remove', ['']+list(removable), format_func=lambda n:n or '— Select participant —')
                    confirmed=st.checkbox('I confirm removal of this participant’s entire entry and tiebreaker.')
                    if st.form_submit_button('Delete selected entry'):
                        if not target or not confirmed:
                            st.error('Select a participant and confirm deletion.')
                        else:
                            fresh=next((e for e in load_entries(db) if e['name']==target),None)
                            if not fresh or not entry_can_be_deleted(db,fresh):
                                st.error('This entry no longer qualifies for deletion.')
                            else:
                                db.execute('DELETE FROM entries WHERE name=? AND created_at=?',(target,fresh['created_at']))
                                st.session_state['entry_deleted_notice']=f'Entry removed for {target}. They may resubmit before the applicable deadline.'
                                st.rerun()

            render_admin_late_entry(db,admin)

            st.subheader('Publish participant picks')
            revealed=setting(db,'picks_revealed')=='true'
            if revealed:st.success('All picks are published. Public submissions are permanently closed.')
            else:
                st.write(f'{len(es)} entries received. Christmas Day picks remain hidden, including from the administrator.')
                if is_open(db): st.warning('Publishing all picks now will close ALL remaining submissions immediately. For Christmas Eve, do not use this button; only the Christmas Eve selections reveal automatically.')
                confirm=st.checkbox('I confirm that entries should close and all picks become public.')
                if st.button('Publish all participant picks permanently',disabled=not confirm or not es):
                    set_setting(db,'picks_revealed','true');st.rerun()
            st.subheader('Comments moderation')
            posts=db.rows('SELECT * FROM comments ORDER BY created_at DESC')
            if posts:
                options={p['id']: f"{p['name']} — {p['message'][:60] or '[Photo/video]'} — {p['created_at']}" for p in posts}
                selected=st.selectbox('Select comment to edit or delete',list(options),format_func=options.get,key='moderate_comment')
                post=next(p for p in posts if p['id']==selected)
                is_poll=bool(db.rows('SELECT post_id FROM comment_polls WHERE post_id=?',(selected,)))
                if post['photo']:
                    render_comment_media(db,post,'post',with_reactions=False)
                with st.form('admin_edit_'+selected):
                    message=st.text_area('Edit comment text',value=post['message'],max_chars=2000,disabled=is_poll)
                    if is_poll:st.caption('Poll question and voting options are preserved to protect existing votes.')
                    replacement=st.file_uploader('Replace attachments (up to 5, 200 MB combined)',type=MEDIA_TYPES,accept_multiple_files=True)
                    remove=st.checkbox('Remove all existing photos or video')
                    save=st.form_submit_button('Save changes')
                if save:
                    try:
                        if remove and replacement:raise ValueError('Choose either removal or replacement, not both.')
                        photo=post['photo']
                        if replacement:photo=prepare_comment(post['name'],message,replacement)
                        elif remove:photo=''
                        if not (message.strip() or photo):raise ValueError('A post must contain text, a photo or a video.')
                        db.execute('UPDATE comments SET message=?,photo=? WHERE id=?',(message.strip(),photo,selected))
                        if photo != post['photo']:
                            db.execute('DELETE FROM photo_reactions WHERE photo_id LIKE ?',('post:'+selected+':%',))
                        st.session_state['moderation_notice']='Post updated.'
                        st.rerun()
                    except Exception as exc:st.error(f'Could not update post: {exc}')
                confirm_delete=st.checkbox('Confirm deletion of this post, its replies and any poll votes',key='confirm_delete_'+selected)
                if st.button('Delete selected comment',key='delete_comment',disabled=not confirm_delete):
                    with (db.conn.transaction() if db.pg else db.conn):
                        cur=db.conn.cursor()
                        try:
                            cur.execute(('DELETE FROM photo_reactions WHERE photo_id LIKE ?' if not db.pg else 'DELETE FROM photo_reactions WHERE photo_id LIKE %s'), ('post:'+selected+':%',))
                            for r in db.rows('SELECT id FROM comment_replies WHERE parent_id=?',(selected,)):
                                cur.execute(('DELETE FROM photo_reactions WHERE photo_id LIKE ?' if not db.pg else 'DELETE FROM photo_reactions WHERE photo_id LIKE %s'), ('reply:'+r['id']+':%',))
                            for q in ('DELETE FROM poll_votes WHERE post_id=?','DELETE FROM comment_polls WHERE post_id=?','DELETE FROM comment_replies WHERE parent_id=?','DELETE FROM comments WHERE id=?'):
                                cur.execute(q.replace('?', '%s') if db.pg else q,(selected,))
                        finally:cur.close()
                    st.session_state['moderation_notice']='Post deleted.'
                    st.rerun()
            if 'moderation_notice' in st.session_state:st.success(st.session_state.pop('moderation_notice'))
            st.download_button('Export comments backup',json.dumps(db.rows('SELECT * FROM comments')),file_name='xmas_comments.json',mime='application/json')
            replies=db.rows('SELECT * FROM comment_replies ORDER BY created_at DESC')
            if replies:
                reply_options={r['id']: f"{r['name']} — {r['message'][:60] or '[Photo/video]'} — {r['created_at']}" for r in replies}
                selected_reply=st.selectbox('Select reply to remove',list(reply_options),format_func=reply_options.get,key='moderate_reply')
                if st.button('Delete selected reply',key='delete_reply'):
                    db.execute('DELETE FROM photo_reactions WHERE photo_id LIKE ?',('reply:'+selected_reply+':%',))
                    db.execute('DELETE FROM comment_replies WHERE id=?',(selected_reply,));st.rerun()
            st.download_button('Export replies backup',json.dumps(replies),file_name='xmas_replies.json',mime='application/json')
            st.download_button('Export polls and votes backup',json.dumps({'polls':db.rows('SELECT * FROM comment_polls'),'votes':db.rows('SELECT * FROM poll_votes')}),file_name='xmas_polls.json',mime='application/json')
            st.download_button('Export photo reactions backup',json.dumps(db.rows('SELECT * FROM photo_reactions')),file_name='xmas_reactions.json',mime='application/json')
            chat_history_admin(db)
            st.subheader('Backup & Restore')
            if revealed:
                backup={'version':2,'pool':POOL_ID,'settings':db.rows('SELECT * FROM settings'),'games':games(db),'entries':db.rows('SELECT * FROM entries')}
                st.download_button('Export full backup',json.dumps(backup,indent=2),file_name='xmas_bonanza_backup.json',mime='application/json')
            else:
                st.info('Full backup becomes available after picks are published, so private picks cannot be read from an export.')
            uploaded=st.file_uploader('Restore backup JSON',type=['json'])
            confirm_restore=st.checkbox('Replace current competition data with this backup')
            if st.button('Restore backup',disabled=not uploaded or not confirm_restore):
                try:
                    restore_backup(db,json.loads(uploaded.getvalue()));st.success('Backup restored.');st.rerun()
                except Exception as exc:st.error(f'Restore failed: {exc}')

    with tabs[5]:
        st.subheader("Print Everyone's Selections")
        st.caption('Download a portrait PDF of all published picks and current scores. Refresh ESPN scores in Admin before printing updated results.')
        if setting(db,'picks_revealed')!='true':
            st.info("Selections will be available to print once the administrator publishes everyone's picks.")
            st.button("Print Everyone's Selections (PDF)", disabled=True, key='print_locked')
        elif not es:
            st.info('No entries to print.')
            st.button("Print Everyone's Selections (PDF)", disabled=True, key='print_empty')
        else:
            try:
                pdf = selections_pdf(gs, es, ms)
                st.download_button("Print Everyone's Selections (PDF)", data=pdf, file_name='Xmas_Bonanza_Selections.pdf', mime='application/pdf', key='print_selections')
            except ImportError:
                st.error('PDF generation requires reportlab in requirements.txt.')

    with tabs[6]:
        st.subheader('💬 Talk Shit & Formally Press Someone Due to Overconfidence (AKA Fast Jimma)-Comments')
        st.caption('Post friendly trash talk or share up to five attachments per post or reply (200 MB combined). One video max, up to 30 MB. All posts are public. Times are Pacific.')
        generation=st.session_state.get('comment_composer_generation',0)
        if st.session_state.pop('comment_post_success',False):
            st.success('Comment posted successfully.')
        with st.container(border=True):
            author=st.text_input('Your name',max_chars=60,key=f'composer_author_{generation}')
            message=st.text_area('Talk shit',max_chars=2000,key=f'composer_message_{generation}')
            include_poll=st.radio('Is this a poll question?', ['No','Yes'],horizontal=True,key=f'include_poll_{generation}')=='Yes'
            options=[]
            if include_poll:
                with st.container(border=True):
                    st.markdown('**Poll voting options**')
                    st.caption('Use the Talk shit field above for your poll question. Enter at least two possible answers below.')
                    option_count=st.number_input('Number of possible answers',min_value=2,max_value=20,value=2,step=1,key=f'poll_option_count_{generation}')
                    options=[st.text_input(f'Voting option {i+1}',max_chars=150,key=f'composer_option_{generation}_{i}').strip() for i in range(option_count)]
            upload=st.file_uploader('Upload up to 5 photos (200 MB combined; optional)',type=MEDIA_TYPES,accept_multiple_files=True,key=f'comment_photo_{generation}',help='You may include one video (30 MB max) as one of your five attachments.')
            posted=st.button('Post',key='submit_comment')
        if posted:
            try:
                photo=prepare_comment(author,message,upload)
                if include_poll and (not message.strip() or any(not o for o in options) or len({o.casefold() for o in options})!=len(options)):
                    raise ValueError('Enter a poll question and at least two distinct, nonblank answers.')
                db.create_post((uuid.uuid4().hex,author.strip(),message.strip(),photo,datetime.now(timezone.utc).isoformat()),options)
                st.session_state['comment_composer_generation']=generation+1
                st.session_state['comment_post_success']=True
                st.rerun()
            except Exception as exc:
                st.error(f'Could not post: {exc}')
        st.button('Refresh comments',key='refresh_comments')
        posts=db.rows('SELECT * FROM comments ORDER BY created_at DESC, id DESC')
        replies=db.rows('SELECT * FROM comment_replies ORDER BY created_at ASC, id ASC')
        st.caption(f'{len(posts)} comments • {len(replies)} replies • Newest posts first')
        if not posts:st.info('No comments yet. Be the first to talk shit!')
        for post in posts:
            with st.container(border=True):
                st.text(post['name'])
                stamp=datetime.fromisoformat(post['created_at']).astimezone(TZ)
                st.caption(stamp.strftime('%b %d, %Y • %I:%M %p %Z'))
                if post['message']:st.text(post['message'])
                if post['photo']:render_comment_media(db,post,'post')
                poll=db.rows('SELECT options FROM comment_polls WHERE post_id=?',(post['id'],))
                if poll:render_poll(db,post['id'],json.loads(poll[0]['options']))
                thread=[r for r in replies if r['parent_id']==post['id']]
                for reply in thread:
                    with st.container(border=True):
                        st.text('↳ '+reply['name'])
                        stamp=datetime.fromisoformat(reply['created_at']).astimezone(TZ)
                        st.caption(stamp.strftime('%b %d, %Y • %I:%M %p %Z'))
                        if reply['message']:st.text(reply['message'])
                        if reply['photo']:render_comment_media(db,reply,'reply')
                with st.expander(f"Reply to {post['name']} ({len(thread)} replies)"):
                    with st.form('reply_'+post['id'],clear_on_submit=True):
                        reply_author=st.text_input('Your name',max_chars=60)
                        reply_message=st.text_area('Your reply',max_chars=2000)
                        reply_upload=st.file_uploader('Upload up to 5 reply photos (200 MB combined; optional)',type=MEDIA_TYPES,accept_multiple_files=True,key='reply_photo_'+post['id'],help='You may include one video (30 MB max) as one of your five attachments.')
                        reply_posted=st.form_submit_button('Post Reply')
                    if reply_posted:
                        try:
                            photo=prepare_comment(reply_author,reply_message,reply_upload)
                            if not db.rows('SELECT id FROM comments WHERE id=?',(post['id'],)):
                                raise ValueError('This post has been removed.')
                            db.execute('INSERT INTO comment_replies(id,parent_id,name,message,photo,created_at) VALUES(?,?,?,?,?,?)',
                                       (uuid.uuid4().hex,post['id'],reply_author.strip(),reply_message.strip(),photo,datetime.now(timezone.utc).isoformat()))
                            st.rerun()
                        except Exception as exc:
                            st.error(f'Could not post reply: {exc}')


if __name__=='__main__':app()
