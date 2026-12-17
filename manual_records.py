"""楽天の画面を本人が照合した後の手入力用。自動処理から起動しない。"""
import argparse
from datetime import date, datetime
import sqlite3

import manual_check as book
from swing.forward import JST


def refresh(home, first):
    import paper_daily as daily
    with daily.exclusive(home):
        daily.refresh(home, daily.history(home, first), daily.clock(), offline=True)


def today():
    return datetime.now(JST).date().isoformat()


def editor(root, home, first):
    from tkinter import StringVar, ttk, messagebox

    path = book.location(home)
    state = book.read(path,today())
    root.title("AUTOVEST ｜ 本人の照合メモ")
    root.resizable(False, False)
    frame = ttk.Frame(root, padding=22)
    frame.grid()
    def line(text, n, **style):
        label = ttk.Label(frame,text=text,**style)
        label.grid(column=0, row=n, columnspan=2, sticky="w", pady=5)
        return label
    line("10万円枠の照合メモ",0,font=("Yu Gothic UI",16,"bold"))
    line("楽天への送信機能はありません。手入力の記録だけを保存します。",1)
    status = line("",2,foreground="#006858")
    fields = {}
    for i,(key,label) in enumerate((("action","確認した内容"),("day","取引日・確認日"),
            ("code","銘柄コード（4桁）"),("price","約定単価（円）"),("fee","実際の片道手数料（円）"),
            ("until","売り条件の有効期限")),3):
        ttk.Label(frame,text=label).grid(row=i,column=0,pady=6,sticky="w")
        fields[key] = var = StringVar(root)
        if key == "action":
            widget = ttk.Combobox(frame,textvariable=var,width=34,state="readonly",
                                  values=list(book.ACTIONS.values()))
        else:
            widget = ttk.Entry(frame,textvariable=var,width=36)
        widget.grid(row=i,column=1,padx=(10,0))
    line("日付は YYYY-MM-DD。単価と手数料は約定時のみ入力。無料なら 0。",10)
    line("1社100株専用。分割・数量違いは「注文状態不明」として照合を優先。",11)
    line("買い手続き中 → 買い約定 → 売り条件確認 → 売り約定 の順に記録。",12)
    line("売りの失効・一部約定・通信切断時は再送せず、楽天の注文照会を確認。",13)
    def reset():
        status.config(text=f"{state['state']}　{state['code'] or ''}　記録 {state['count']}件　確定損益 {state['realized']:+,.2f}円")
        for v in fields.values():
            v.set("")
        fields["day"].set(today())
        fields["code"].set(state["code"] or "")
    def update():
        try:
            refresh(home,first)
            messagebox.showinfo("反映しました","ダッシュボードを再読み込みしてください。",parent=root)
        except Exception:
            messagebox.showwarning("画面への反映保留","記録を二重登録せず、後で「画面へ反映」を押してください。",parent=root)
    def save():
        nonlocal state
        values = {k:v.get().strip() for k,v in fields.items()}
        actions = {v:k for k,v in book.ACTIONS.items()}
        if values["action"] not in actions:
            messagebox.showwarning("未入力","確認した内容を選択してください。",parent=root)
            return
        msg = "　".join(v for v in values.values() if v)
        if not messagebox.askyesno("本人の記録だけを追加",msg+"\n\n楽天の表示と照合しましたか？\n追記後の直接編集はできません。",parent=root):
            return
        values["action"] = actions[values["action"]]
        values["code"] = values["code"].upper()
        try:
            state = book.append(path,today(),state["version"],values)
        except ValueError as exc:
            messagebox.showerror("保存できません",str(exc),parent=root)
            return
        except (OSError,sqlite3.Error,TypeError,LookupError):
            messagebox.showerror("要照合","保存結果を確認してから開き直してください。",parent=root)
            return
        reset()
        update()
    reset()
    ttk.Button(frame,text="画面へ反映",command=update).grid(row=14,column=0,pady=14)
    ttk.Button(frame,text="照合メモに追記",command=save).grid(row=14,column=1,pady=14)
    return fields


def main():
    from light_windows import root_dir
    from team_inputs import private_folder
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start",type=date.fromisoformat,required=True)
    parser.add_argument("--init", action="store_true")
    args = parser.parse_args()
    home = private_folder(root_dir().parent/"paper-light")
    if args.init:
        book.initialize(book.location(home))
        return
    import tkinter as tk
    from tkinter import messagebox
    root = tk.Tk()
    try:
        editor(root,home,args.start.isoformat())
    except Exception:
        root.withdraw()
        messagebox.showerror("要確認","台帳を読み込めません。楽天で注文と残高を確認してください。",parent=root)
        root.destroy()
        return
    root.mainloop()


if __name__ == "__main__":
    main()
