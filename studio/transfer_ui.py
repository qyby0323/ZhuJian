"""Native, asynchronous sending and receiving for 竹间."""
from pathlib import Path
import queue
import threading
import tkinter as tk
from tkinter import ttk, filedialog

from studio.paper import PaperScroll
from studio.transfer import (Peer, TransferClient, TransferError, available_addresses,
                             create_receiver)


class TransferPage:
    def __init__(self, parent, app):
        self.app = app
        self.root = app.root
        self.closed = False
        self.busy = False
        self.server = None
        self.client = None
        self._pending_client = None
        self._resource_lock = threading.Lock()
        self._worker_thread = None
        self.events = queue.Queue()
        self.controls = []
        self.remote_files = []
        self.data_dir = Path(app.settings.path).parent / 'studio' / 'transfer'
        self.inbox = self.data_dir / 'received'
        self.address = tk.StringVar(value='127.0.0.1')
        self.inbox_label = tk.StringVar(value=str(self.inbox))
        self.status = tk.StringVar(value='选择「本机接收」或「连接对方」。服务只在点击开启后运行。')
        self.url = tk.StringVar()
        self.pin = tk.StringVar()
        self.code = tk.StringVar()
        scroll = PaperScroll(parent, parent.cget('bg'))
        scroll.pack(fill='both', expand=True)
        app._header(scroll.body, '竹间互传', '同一局域网里的文件往来。核对指纹、配对，再轻轻递出一份资料。')
        self.notebook = notebook = ttk.Notebook(scroll.body)
        notebook.pack(fill='both', expand=True, padx=28, pady=(0, 12))
        receive = ttk.Frame(notebook, padding=18)
        send = ttk.Frame(notebook, padding=18)
        notebook.add(receive, text='本机接收与分享')
        notebook.add(send, text='连接对方与发送')
        self._receive_tab(receive)
        self._send_tab(send)
        status_label = self._wrapped_label(scroll.body, textvariable=self.status, margin=56)
        status_label.pack(fill='x', padx=28, pady=6)
        self.progress = ttk.Progressbar(scroll.body, mode='determinate', maximum=100)
        self.progress.pack(fill='x', padx=28, pady=6)
        ttk.Button(scroll.body, text='取消当前传输', command=self.cancel).pack(anchor='e', padx=28, pady=(0, 16))
        self.poll_job = self.root.after(100, self._poll)

    @staticmethod
    def _wrapped_label(parent, *, margin=0, **kwargs):
        label = ttk.Label(parent, wraplength=240, **kwargs)
        parent.bind('<Configure>', lambda event: label.configure(
            wraplength=max(180, event.width - margin)), add='+')
        return label

    def _button(self, parent, text, command):
        button = ttk.Button(parent, text=text, command=command)
        self.controls.append(button)
        return button

    def _receive_tab(self, parent):
        row = ttk.Frame(parent)
        row.pack(fill='x', pady=(0, 10))
        ttk.Label(row, text='接收地址').pack(side='left', padx=(0, 12))
        addresses = available_addresses()
        self.host_picker = ttk.Combobox(row, textvariable=self.address, values=addresses, width=23)
        self.host_picker.pack(side='left')
        self._button(row, '开启接收', self.start_receiver).pack(side='left', padx=8)
        self._button(row, '停止接收', self.stop_receiver).pack(side='left')
        self._wrapped_label(parent, margin=36,
            text='127.0.0.1 仅供本机；跨设备请选本机局域网 IP。每次连接有效期 10 分钟，单文件上限 512 MiB。').pack(fill='x', pady=(0, 10))
        folder = ttk.Frame(parent)
        folder.pack(fill='x', pady=(0, 10))
        self._wrapped_label(folder, textvariable=self.inbox_label, margin=150).pack(side='left', fill='x', expand=True)
        self._button(folder, '选择接收目录', self.choose_inbox).pack(side='right')
        self.connection_text = tk.Text(parent, height=7, wrap='word', font=('Microsoft YaHei UI', 10),
                                       relief='flat', padx=12, pady=10, state='disabled')
        self.connection_text.pack(fill='x', pady=5)
        self._button(parent, '复制本次连接信息', self.copy_connection).pack(anchor='e', pady=5)
        self._button(parent, '添加供对方下载的文件', self.offer_file).pack(anchor='w', pady=5)
        self.offers = ttk.Treeview(parent, columns=('name', 'size'), show='headings', height=3)
        self.offers.heading('name', text='本次分享文件')
        self.offers.heading('size', text='大小')
        self.offers.column('name', width=420)
        self.offers.column('size', width=130, stretch=False)
        self.offers.pack(fill='both', expand=True)
        self._set_connection('尚未开启接收。仅分享你主动添加的文件，收到的文件不会自动公开。')

    def _send_tab(self, parent):
        parent.columnconfigure(1, weight=1)
        fields = [('对方连接地址', self.url), ('SHA-256 指纹', self.pin), ('配对码', self.code)]
        for index, (label, variable) in enumerate(fields):
            ttk.Label(parent, text=label).grid(row=index, column=0, sticky='w', padx=(0, 12), pady=6)
            ttk.Entry(parent, textvariable=variable, show='*' if index == 2 else '').grid(row=index, column=1, sticky='ew', pady=6)
        self._wrapped_label(parent, margin=36,
            text='先面对面或通过可信消息核对接收方的指纹，再点击配对。地址中包含临时令牌，请勿公开分享。').grid(row=3, column=0, columnspan=2, sticky='ew', pady=8)
        actions = ttk.Frame(parent)
        actions.grid(row=4, column=0, columnspan=2, sticky='ew', pady=8)
        self._button(actions, '核对指纹并配对', self.pair).pack(side='left')
        self._button(actions, '发送文件', self.send_file).pack(side='left', padx=8)
        self._button(actions, '刷新对方分享', self.refresh_files).pack(side='left')
        self.remote = ttk.Treeview(parent, columns=('name', 'size'), show='headings', height=5)
        self.remote.heading('name', text='对方主动分享的文件')
        self.remote.heading('size', text='大小')
        self.remote.column('name', width=420)
        self.remote.column('size', width=130, stretch=False)
        self.remote.grid(row=5, column=0, columnspan=2, sticky='nsew', pady=10)
        self._button(parent, '下载选中文件…', self.download_file).grid(row=6, column=1, sticky='e')
        self._wrapped_label(parent, margin=36,
            text='下载完成后才出现正式文件；重名自动加编号。未完成的下载以 .part 保留，不覆盖已有资料。').grid(row=7, column=0, columnspan=2, sticky='ew', pady=10)

    def _set_connection(self, text):
        self.connection_text.configure(state='normal')
        self.connection_text.delete('1.0', 'end')
        self.connection_text.insert('1.0', text)
        self.connection_text.configure(state='disabled')

    def _work(self, title, operation, success=None):
        if self.closed or self.busy:
            return
        self.busy = True
        self.status.set(title)
        self.progress['value'] = 0
        for button in self.controls:
            button.configure(state='disabled')
        def run():
            try:
                result = operation()
                self.events.put(('success', result, success))
            except Exception as exc:
                self.events.put(('error', str(exc), None))
        self._worker_thread = threading.Thread(target=run, daemon=True, name='zhujian-transfer')
        self._worker_thread.start()

    def _poll(self):
        if self.closed:
            return
        for _ in range(100):
            try:
                kind, value, callback = self.events.get_nowait()
            except queue.Empty:
                break
            if kind == 'progress':
                done, total = value
                self.progress['value'] = 100 * done / max(total, 1)
                self.status.set(f'正在传输：{done / 1048576:.1f} / {total / 1048576:.1f} MiB')
                continue
            if kind == 'received':
                self.status.set('已接收：' + str(value))
                continue
            self.busy = False
            for button in self.controls:
                button.configure(state='normal')
            if kind == 'error':
                self.status.set('未完成：' + value)
            elif callback:
                callback(value)
            self._pending_client = None
        self.poll_job = self.root.after(100, self._poll)

    def _progress(self, done, total):
        self.events.put(('progress', (done, total), None))

    def choose_inbox(self):
        if self.server and self.server.status().running:
            self.status.set('请先停止接收，再更换目录。')
            return
        directory = filedialog.askdirectory(parent=self.root, title='选择接收目录')
        if directory:
            self.inbox = Path(directory)
            self.inbox_label.set(str(self.inbox))

    def start_receiver(self):
        if self.closed or self.busy:
            return
        if self.server and self.server.status().running:
            self.status.set('接收服务已开启。需要新连接时请先停止。')
            return
        from studio.transfer import private_address
        try:
            host = private_address(self.address.get().strip())
        except TransferError as exc:
            self.status.set(str(exc))
            return
        inbox = self.inbox
        def start():
            server = create_receiver(inbox, self.data_dir / 'sessions')
            with self._resource_lock:
                if self.closed:
                    server.stop()
                    return None
                self.server = server
            server.on_received = lambda event: self.events.put(('received', event.path, None))
            try:
                result = server.start(host, 0)
            except Exception:
                server.stop()
                raise
            finally:
                if self.closed:
                    server.stop()
            return result
        def started(status):
            children = self.offers.get_children()
            if children:
                self.offers.delete(*children)
            self._set_connection(f'连接地址：{status.url}\n\nSHA-256 指纹：{status.certificate.sha256}\n\n配对码：{status.pairing_code}\n有效期至：{status.expires_at}')
            self.status.set('接收已开启。请把连接信息交给对方，并核对完整指纹。')
        self._work('正在建立本次接收会话…', start, started)

    def stop_receiver(self):
        if not self.server:
            return
        def stopped(_):
            self._set_connection('接收已停止。旧地址与配对码不再可用。')
            self.status.set('接收已停止。已收到的文件保留。')
        self._work('正在停止接收…', self.server.stop, stopped)

    def copy_connection(self):
        if not self.server or not self.server.status().running:
            self.status.set('请先开启接收。')
            return
        self.root.clipboard_clear()
        self.root.clipboard_append(self.connection_text.get('1.0', 'end-1c'))
        self.status.set('连接信息已复制。仅交给本次接收资料的可信对象。')

    def offer_file(self):
        if not self.server or not self.server.status().running:
            self.status.set('请先开启接收。')
            return
        path = filedialog.askopenfilename(parent=self.root, title='选择本次分享的文件')
        if path:
            def offered(item):
                self.offers.insert('', 'end', values=(item.display_name, f'{item.size / 1048576:.2f} MiB'))
                self.status.set('已加入本次分享，停止接收后即失效。')
            self._work('正在准备分享…', lambda: self.server.add_download(path), offered)

    def pair(self):
        if self.closed or self.busy:
            return
        try:
            peer = Peer.parse(self.url.get(), self.pin.get())
            candidate = TransferClient(peer)
            code = self.code.get()
        except TransferError as exc:
            self.status.set(str(exc))
            return
        self.client = None
        self._pending_client = candidate
        def paired(_):
            if candidate.cancel_event.is_set():
                self.status.set('配对已取消，请重新配对后再发送。')
                return
            self.client = candidate
            self.status.set('已核对指纹并配对，可以发送或下载文件。')
        self._work('正在核对证书并配对…', lambda: candidate.pair(code), paired)

    def _ready_client(self):
        if not self.client:
            self.status.set('请先填写对方的连接信息并完成配对。')
            return None
        try:
            current = Peer.parse(self.url.get(), self.pin.get())
        except TransferError as exc:
            self.status.set(str(exc))
            return None
        if current != self.client.peer:
            self.status.set('连接信息已更改，请重新配对。')
            return None
        self.client.cancel_event.clear()
        return self.client

    def send_file(self):
        client = self._ready_client()
        if not client:
            return
        path = filedialog.askopenfilename(parent=self.root, title='选择要发送的文件')
        if path:
            self._work('正在发送文件…', lambda: client.upload(path, self._progress),
                       lambda result: self.status.set(f"发送完成，对方确认收到 {result['size']} 字节。"))

    def refresh_files(self):
        client = self._ready_client()
        if not client:
            return
        def refreshed(files):
            self.remote_files = files
            children = self.remote.get_children()
            if children:
                self.remote.delete(*children)
            for item in files:
                self.remote.insert('', 'end', iid=item['id'], values=(item['name'], f"{item['size']/1048576:.2f} MiB"))
            self.status.set(f'对方分享了 {len(files)} 个文件。')
        self._work('正在读取对方分享…', client.list_files, refreshed)

    def download_file(self):
        client = self._ready_client()
        selected = self.remote.selection()
        if not client:
            return
        if not selected:
            self.status.set('请先选中要下载的文件。')
            return
        item = next((row for row in self.remote_files if row['id'] == selected[0]), None)
        if item is None:
            return
        folder = filedialog.askdirectory(parent=self.root, title='选择下载保存目录')
        if folder:
            self._work('正在下载…', lambda: client.download(item, folder, self._progress),
                       lambda path: self.status.set('下载完成：' + str(path)))

    def cancel(self):
        clients = [client for client in (self.client, self._pending_client) if client is not None]
        for client in clients:
            client.cancel()
        if clients:
            self.status.set('已请求取消当前网络操作。')

    def close(self):
        with self._resource_lock:
            if self.closed:
                return
            self.closed = True
            server = self.server
        for client in (self.client, self._pending_client):
            if client is not None:
                client.cancel()
        try:
            self.root.after_cancel(self.poll_job)
        except tk.TclError:
            pass
        if server:
            server.stop()


def build(parent, app):
    return TransferPage(parent, app)
