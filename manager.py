"""RSS Generator V1.1.1 desktop manager. No web server or stored credentials."""
import sys

# Use Windows native CA trust (including IT-managed CAs) before importing HTTP libraries.
# This does not turn off certificate or hostname verification.
if sys.platform == "win32":
    import truststore
    truststore.inject_into_ssl()

import copy
import json
import os
import queue
import threading
import tkinter as tk
from tkinter import ttk, messagebox, filedialog
from pathlib import Path
import webbrowser

from requests.exceptions import SSLError
from generate import extract_html
from manager_core import (DEFAULT_EXCLUDE, PAGES, detect, download_page, remote_sources,
                          remote_status, sync_sources, validate_source, validate_all)

APP_DIR = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "RSSGenerator"
DRAFT = APP_DIR / "manager-draft.json"
BASE = Path(__file__).resolve().parent
BG = "#f1f5f9"
INK = "#17324d"
ACCENT = "#1169af"


class App:
    def __init__(self, root):
        self.root = root
        root.title("RSS Generator V1.1.1｜網站管理")
        root.geometry("1280x820")
        root.minsize(960, 700)
        root.configure(bg=BG)
        style = ttk.Style(root)
        style.theme_use("clam")
        style.configure(".", font=("Microsoft JhengHei UI", 10))
        style.configure("TFrame", background=BG)
        style.configure("TLabel", background=BG, foreground=INK)
        style.configure("Title.TLabel", font=("Microsoft JhengHei UI", 22, "bold"), foreground=INK)
        style.configure("Sub.TLabel", font=("Microsoft JhengHei UI", 10), foreground="#52677d")
        style.configure("Accent.TButton", background=ACCENT, foreground="white", padding=8)
        style.map("Accent.TButton", background=[("active", "#0c5590"), ("disabled", "#8199ab")])
        style.configure("TButton", padding=6)
        style.configure("Treeview", rowheight=28, background="white", fieldbackground="white")
        style.configure("Treeview.Heading", font=("Microsoft JhengHei UI", 10, "bold"))
        self.configs = json.loads((BASE/"sources.json").read_text(encoding="utf-8"))
        self.baseline = copy.deepcopy(self.configs)
        self.selected = None
        self.statuses = {}
        self.candidates = []
        self.jobs = queue.Queue()
        self.busy = False
        self.controls = []
        if DRAFT.exists():
            try:
                draft = json.loads(DRAFT.read_text(encoding="utf-8"))
                self.configs = validate_all(draft["configs"])
                self.baseline = validate_all(draft["baseline"])
            except Exception:
                messagebox.showwarning("草稿", "本機草稿無法讀取；改用專案 sources.json。")
                self.configs = json.loads((BASE/"sources.json").read_text(encoding="utf-8"))
                self.baseline = copy.deepcopy(self.configs)
        self.var = {k:tk.StringVar() for k in ("id", "name", "url", "kind", "rule", "limit", "minimum_items", "min_title_length", "include_url", "exclude_url")}
        self.enabled = tk.BooleanVar(value=True)
        self.js = tk.BooleanVar(value=False)
        self.notice = tk.StringVar(value="本機草稿；修改後必須同步 GitHub 才會發布。")
        self.dirty = tk.StringVar()
        self.selected_status = tk.StringVar(value="選擇網站查看狀態")
        self.build()
        self.refresh_sources()
        if self.configs:
            self.select_source(self.configs[0]["id"])
        else:
            self.new()
        self.root.after(100, self.poll)

    def button(self, parent, title, fn, accent=False, **kwargs):
        b = ttk.Button(parent, text=title, command=fn, style="Accent.TButton" if accent else "TButton", **kwargs)
        self.controls.append(b)
        return b

    def build(self):
        top = ttk.Frame(self.root, padding=(22,16,22,8))
        top.pack(fill="x")
        ttk.Label(top, text="RSS Generator", style="Title.TLabel").pack(side="left")
        ttk.Label(top, text="V1.1.1  ·  本機網站管理", style="Sub.TLabel").pack(side="left", padx=12)
        ttk.Label(top, textvariable=self.dirty, style="Sub.TLabel").pack(side="right")
        bar = ttk.Frame(self.root, padding=(22,0,22,12))
        bar.pack(fill="x")
        for title, fn in [("重新載入 GitHub", self.reload),("更新雲端狀態", self.refresh_status),("匯出設定", self.export),("開啟訂閱清單",lambda:webbrowser.open(PAGES))]:
            self.button(bar,title,fn).pack(side="left",padx=(0,6))
        self.button(bar,"同步 GitHub",self.sync,True).pack(side="right")
        pane = ttk.Panedwindow(self.root, orient="horizontal")
        pane.pack(fill="both",expand=True,padx=22,pady=(0,12))
        left=ttk.Frame(pane,padding=10)
        pane.add(left,weight=1)
        ttk.Label(left,text="監控來源",font=("Microsoft JhengHei UI",13,"bold")).pack(anchor="w",pady=(0,8))
        self.sources=ttk.Treeview(left,columns=("state","count"),show="tree headings",selectmode="browse",height=12)
        self.sources.heading("#0",text="名稱");self.sources.column("#0",width=190,minwidth=100)
        self.sources.heading("state",text="狀態");self.sources.column("state",width=75,stretch=False)
        self.sources.heading("count",text="篇數");self.sources.column("count",width=55,stretch=False)
        self.sources.pack(fill="both",expand=True)
        self.sources.bind("<<TreeviewSelect>>",self.on_source)
        lb=ttk.Frame(left);lb.pack(fill="x",pady=8)
        self.button(lb,"新增",self.new).pack(side="left",padx=(0,4))
        self.button(lb,"停用 / 啟用",self.toggle).pack(side="left",padx=(0,4))
        self.button(lb,"刪除",self.remove).pack(side="left")
        self.button(left,"複製 RSS 訂閱網址",self.copy_url).pack(fill="x",pady=(2,5))
        ttk.Label(left,textvariable=self.selected_status,wraplength=280,justify="left",style="Sub.TLabel").pack(anchor="w",pady=8)
        right=ttk.Frame(pane,padding=10)
        pane.add(right,weight=3)
        form=ttk.Frame(right);form.pack(fill="x")
        form.columnconfigure(1,weight=1)
        form.columnconfigure(3,weight=1)
        self.id_entry=ttk.Entry(form,textvariable=self.var["id"])
        ttk.Label(form,text="來源 ID").grid(row=0,column=0,sticky="w",padx=(0,8),pady=4)
        self.id_entry.grid(row=0,column=1,sticky="ew",padx=(0,12),pady=4)
        ttk.Label(form,text="網站名稱").grid(row=0,column=2,sticky="w",padx=(0,8))
        ttk.Entry(form,textvariable=self.var["name"]).grid(row=0,column=3,sticky="ew")
        ttk.Label(form,text="網站網址").grid(row=1,column=0,sticky="w",pady=4)
        ttk.Entry(form,textvariable=self.var["url"]).grid(row=1,column=1,columnspan=3,sticky="ew",pady=4)
        ttk.Label(form,text="規則類型").grid(row=2,column=0,sticky="w")
        ttk.Combobox(form,textvariable=self.var["kind"],values=("css","xpath"),state="readonly",width=8).grid(row=2,column=1,sticky="w",pady=4)
        ttk.Label(form,text="擷取規則").grid(row=2,column=2,sticky="w",padx=(0,8))
        ttk.Entry(form,textvariable=self.var["rule"]).grid(row=2,column=3,sticky="ew")
        ttk.Label(form,text="保留篇數").grid(row=3,column=0,sticky="w",pady=4)
        ttk.Spinbox(form,from_=1,to=200,textvariable=self.var["limit"],width=8).grid(row=3,column=1,sticky="w")
        ttk.Label(form,text="最低擷取篇數").grid(row=3,column=2,sticky="w",padx=(0,8))
        ttk.Spinbox(form,from_=1,to=200,textvariable=self.var["minimum_items"],width=8).grid(row=3,column=3,sticky="w")
        ttk.Label(form,text="最短標題").grid(row=4,column=0,sticky="w",pady=4)
        ttk.Spinbox(form,from_=1,to=100,textvariable=self.var["min_title_length"],width=8).grid(row=4,column=1,sticky="w")
        ttk.Checkbutton(form,text="啟用來源",variable=self.enabled).grid(row=4,column=2,sticky="w")
        ttk.Checkbutton(form,text="JavaScript 動態網頁",variable=self.js).grid(row=4,column=3,sticky="w")
        for i,(key,label) in enumerate([("include_url","包含網址規則"),("exclude_url","排除網址規則")],5):
            ttk.Label(form,text=label).grid(row=i,column=0,sticky="w",pady=4)
            ttk.Entry(form,textvariable=self.var[key]).grid(row=i,column=1,columnspan=3,sticky="ew")
        actions=ttk.Frame(right);actions.pack(fill="x",pady=8)
        self.button(actions,"自動辨識",self.autodetect).pack(side="left",padx=(0,6))
        self.button(actions,"測試 / 預覽",self.preview).pack(side="left",padx=(0,6))
        self.button(actions,"儲存網站設定",self.save,True).pack(side="right")
        ttk.Label(right,text="選擇候選規則，即可查看實際擷取文章。請確認標題、日期與連結，再儲存。",style="Sub.TLabel",wraplength=700).pack(anchor="w",pady=(0,7))
        self.nb=ttk.Notebook(right);self.nb.pack(fill="both",expand=True)
        ctab=ttk.Frame(self.nb,padding=5);ptab=ttk.Frame(self.nb,padding=5)
        self.nb.add(ctab,text="自動辨識結果");self.nb.add(ptab,text="文章預覽")
        self.candidate_tree=self.table(ctab,[("rule","CSS 規則",260),("number","筆數",60),("preview","第一篇文章",320)])
        self.candidate_tree.bind("<<TreeviewSelect>>",self.pick_candidate)
        self.preview_tree=self.table(ptab,[("title","文章標題",300),("date","發文日期（UTC）",190),("url","原文網址",360)])
        self.preview_tree.bind("<Double-1>",self.open_article)
        bottom=ttk.Frame(self.root,padding=(22,0,22,12));bottom.pack(fill="x")
        ttk.Label(bottom,textvariable=self.notice,wraplength=1100,style="Sub.TLabel").pack(anchor="w")

    def table(self, parent, columns):
        ids=[c[0] for c in columns]
        tree=ttk.Treeview(parent,columns=ids,show="headings",selectmode="browse",height=8)
        for key,label,w in columns:
            tree.heading(key,text=label);tree.column(key,width=w,minwidth=60,stretch=False)
        vs=ttk.Scrollbar(parent,orient="vertical",command=tree.yview);hs=ttk.Scrollbar(parent,orient="horizontal",command=tree.xview)
        tree.configure(yscrollcommand=vs.set,xscrollcommand=hs.set)
        parent.rowconfigure(0,weight=1);parent.columnconfigure(0,weight=1)
        tree.grid(row=0,column=0,sticky="nsew");vs.grid(row=0,column=1,sticky="ns");hs.grid(row=1,column=0,sticky="ew")
        return tree

    def persist(self):
        APP_DIR.mkdir(parents=True,exist_ok=True)
        tmp=DRAFT.with_suffix(".tmp")
        tmp.write_text(json.dumps({"configs":self.configs,"baseline":self.baseline},ensure_ascii=False,indent=2),encoding="utf-8")
        tmp.replace(DRAFT)

    def refresh_sources(self):
        self.sources.delete(*self.sources.get_children())
        for c in self.configs:
            r=self.statuses.get(c["id"],{})
            state=("停用" if not c.get("enabled",True) else {"ok":"正常","error":"異常","disabled":"停用"}.get(r.get("state"),"未查詢"))
            self.sources.insert("", "end",iid=c["id"],text=c["name"],values=(state,r.get("count","—")))
        self.dirty.set("未同步變更" if self.configs!=self.baseline else f"{len(self.configs)} 個來源")
        if self.selected and self.sources.exists(self.selected):
            self.sources.selection_set(self.selected)
        self.update_status_label()

    def update_status_label(self):
        r=self.statuses.get(self.selected,{})
        if not self.selected:
            self.selected_status.set("尚未選擇已儲存的網站")
        elif not r:
            self.selected_status.set("尚無雲端狀態；可點選「更新雲端狀態」。")
        else:
            self.selected_status.set("最後成功："+r.get("last_success","尚無")+"\n新增："+str(r.get("added",0))+" 篇  |  連續失敗："+str(r.get("failures",0))+" 次\n最新："+r.get("newest","—")+"\n錯誤："+(r.get("error") or "無"))

    def clear_preview(self):
        self.candidates=[]
        self.candidate_tree.delete(*self.candidate_tree.get_children())
        self.preview_tree.delete(*self.preview_tree.get_children())

    def on_source(self, _=None):
        ids=self.sources.selection()
        if ids and ids[0]!=self.selected:
            self.select_source(ids[0])

    def select_source(self, slug):
        c=next((x for x in self.configs if x["id"]==slug),None)
        if not c:return
        self.selected=slug
        self.id_entry.configure(state="normal")
        kind,rule=next(iter(c["selector"].items()))
        defaults={"kind":kind,"rule":rule,"limit":"50","minimum_items":"2","min_title_length":"8","include_url":"","exclude_url":""}
        for k,v in self.var.items():
            v.set(c.get(k,defaults.get(k,"")))
        self.id_entry.configure(state="readonly")
        self.enabled.set(c.get("enabled",True));self.js.set(c.get("render_js",False))
        self.sources.selection_set(slug)
        self.clear_preview();self.update_status_label()

    def new(self):
        self.selected=None
        self.sources.selection_remove(*self.sources.selection())
        self.id_entry.configure(state="normal")
        defaults={"kind":"css","rule":"h2 a","limit":"50","minimum_items":"2","min_title_length":"4","exclude_url":DEFAULT_EXCLUDE}
        for k,v in self.var.items():v.set(defaults.get(k,""))
        self.enabled.set(True);self.js.set(False);self.clear_preview();self.update_status_label()
        self.notice.set("輸入公開網站名稱、唯一 ID、網址，再自動辨識或測試規則。")

    def form_config(self):
        c={k:v.get().strip() for k,v in self.var.items()}
        c["selector"]={c.pop("kind"):c.pop("rule")}
        for k in ("limit","minimum_items","min_title_length"):c[k]=int(c[k])
        c.update(enabled=self.enabled.get(),render_js=self.js.get())
        for k in ("include_url","exclude_url"):
            if not c[k]:c.pop(k)
        return validate_source(c)

    def guard(self, fn):
        try:return fn()
        except Exception as e:
            messagebox.showerror("設定錯誤",str(e))
            return None

    def save(self):
        def do():
            c=self.form_config()
            if self.selected is None and any(x["id"]==c["id"] for x in self.configs):raise ValueError("ID 已存在")
            if self.selected:
                self.configs=[c if x["id"]==self.selected else x for x in self.configs]
            else:self.configs.append(c)
            self.selected=c["id"];self.persist();self.refresh_sources();self.id_entry.configure(state="readonly")
            self.notice.set("已儲存本機草稿。確認所有網站後按「同步 GitHub」。")
        self.guard(do)

    def toggle(self):
        if not self.selected:return
        c=next(x for x in self.configs if x["id"]==self.selected)
        c["enabled"]=not c.get("enabled",True)
        self.enabled.set(c["enabled"]);self.persist();self.refresh_sources()

    def remove(self):
        if not self.selected:return
        if messagebox.askyesno("移除來源","同步後將停止更新此來源；已發布的 RSS 檔案仍可能存在。確定？"):
            self.configs=[c for c in self.configs if c["id"]!=self.selected]
            self.persist();self.new();self.refresh_sources()

    def copy_url(self):
        if not self.selected:return
        url=PAGES+"feeds/"+self.selected+".xml"
        self.root.clipboard_clear();self.root.clipboard_append(url)
        self.notice.set("已複製："+url+"（首次部署成功後才可訂閱）")

    def export(self):
        file=filedialog.asksaveasfilename(defaultextension=".json",initialfile="sources.json",filetypes=[("JSON","*.json")])
        if file:
            try:
                Path(file).write_text(json.dumps(self.configs,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
                self.notice.set("已匯出網站設定")
            except OSError as e:messagebox.showerror("匯出失敗",str(e))

    def run_async(self, label, job, done):
        if self.busy:return
        self.busy=True
        self.notice.set(label)
        for w in self.controls:w.configure(state="disabled")
        self.sources.state(["disabled"])
        def worker():
            try:self.jobs.put((done,job(),None))
            except Exception as e:self.jobs.put((done,None,e))
        threading.Thread(target=worker,daemon=True).start()

    def poll(self):
        try:
            done,result,error=self.jobs.get_nowait()
            self.busy=False
            for w in self.controls:w.configure(state="normal")
            self.sources.state(["!disabled"])
            if error:
                self.notice.set("操作失敗："+str(error)[:400])
                if isinstance(error, SSLError):
                    messagebox.showerror("HTTPS 憑證驗證失敗", "請確認 Windows 瀏覽器能安全開啟此網站；如為公司網路，請洽資訊部確認 Windows 信任的企業憑證。\n\n程式不會停用 SSL 驗證。\n\n" + str(error))
                else:
                    messagebox.showerror("操作失敗",str(error))
            else:
                try:done(result)
                except Exception as e:messagebox.showerror("操作失敗",str(e))
        except queue.Empty:pass
        self.root.after(100,self.poll)

    def autodetect(self):
        c=self.guard(self.form_config)
        if c is None:return
        def job():
            body,url=download_page(c)
            return detect(body,url,c)
        def done(results):
            self.clear_preview();self.candidates=results
            for i,r in enumerate(results):
                self.candidate_tree.insert("","end",iid=str(i),values=(r["selector"],len(r["items"]),r["items"][0]["title"]))
            self.nb.select(0)
            self.notice.set(f"找到 {len(results)} 組候選規則；點選一組查看文章。" if results else "找不到符合條件的候選，請調整最低字數、篇數或進階規則。")
            if results:self.candidate_tree.selection_set("0")
        self.run_async("正在載入公開網頁並辨識文章清單…",job,done)

    def pick_candidate(self,_=None):
        chosen=self.candidate_tree.selection()
        if not chosen:return
        r=self.candidates[int(chosen[0])]
        self.var["kind"].set("css");self.var["rule"].set(r["selector"])
        self.render_preview(r["items"]);self.notice.set("已選擇 "+r["selector"]+"；文章預覽請切換右側分頁。")

    def preview(self):
        c=self.guard(self.form_config)
        if c is None:return
        def job():
            body,url=download_page(c)
            return extract_html(body,url,c)
        def done(items):
            self.render_preview(items);self.nb.select(1)
            self.notice.set(f"實際擷取 {len(items)} 篇；"+("符合最低篇數。" if len(items)>=c["minimum_items"] else "未達最低篇數，請調整規則。"))
        self.run_async("正在測試目前擷取規則…",job,done)

    def render_preview(self,items):
        self.preview_tree.delete(*self.preview_tree.get_children())
        for i in items:self.preview_tree.insert("","end",values=(i["title"],i["pubDate"] or "未辨識（首次發現日期）",i["link"]))

    def open_article(self,_=None):
        row=self.preview_tree.selection()
        if row:
            url=self.preview_tree.item(row[0],"values")[2]
            if url.startswith(("https://","http://")):webbrowser.open(url)

    def reload(self):
        if self.configs!=self.baseline and not messagebox.askyesno("未同步草稿","重新載入將捨棄本機已儲存但未同步的修改。確定？"):return
        def done(c):
            self.configs=c;self.baseline=copy.deepcopy(c);self.persist();self.new();self.refresh_sources()
            if c:self.select_source(c[0]["id"])
            self.notice.set("已從 GitHub 重新載入最新來源")
        self.run_async("正在讀取 GitHub 最新設定…",remote_sources,done)

    def refresh_status(self):
        def done(s):
            self.statuses={r["id"]:r for r in s.get("sources",[])}
            self.refresh_sources()
            self.notice.set("雲端狀態已更新，時間（UTC）："+s.get("updated","—"))
        self.run_async("正在讀取 GitHub Pages 狀態…",remote_status,done)

    def sync(self):
        if self.configs==self.baseline:
            self.notice.set("沒有需要同步的網站設定修改。");return
        if not messagebox.askyesno("同步 GitHub","即將把已儲存的公開網站設定同步至公開 GitHub 儲存庫並觸發部署。確認？"):return
        configs,baseline=copy.deepcopy(self.configs),copy.deepcopy(self.baseline)
        def done(msg):
            self.baseline=configs;self.persist();self.refresh_sources()
            self.notice.set(msg+"；到 GitHub Actions 確認部署。")
        self.run_async("Git 正在同步，必要時依 Git Credential Manager 指示登入…",lambda:sync_sources(configs,baseline),done)


def main():
    root=tk.Tk();App(root);root.mainloop()


if __name__=="__main__":
    main()
