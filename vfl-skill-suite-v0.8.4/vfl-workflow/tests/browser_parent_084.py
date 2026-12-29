"""Supply an ephemeral URL to the browser test instead of the OS default browser."""
from pathlib import Path
import sys

root=Path(sys.argv[1]).resolve()
sys.path.insert(0,str(root/'VFL-Excel.pyz' if sys.argv[2]=='portable' else Path(__file__).resolve().parents[1]/'scripts'))
import vfl_open
vfl_open.windows_excel=lambda:True
vfl_open.request_browser=lambda url:print(url,flush=True) or True
state=vfl_open.deliver(dict(html=str(root/'review.html'),excel_launcher=True),'auto')
print(state['state'])
assert state['state']=='loaded'
