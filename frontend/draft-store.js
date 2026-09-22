/* Serial writes, per-project crash recovery, and flush-before-switch. */
class DraftStore {
    constructor({ request, storage, status = () => {}, delay = 700 }) {
        Object.assign(this, { request, storage, status, delay });
        this.projectId = null;
        this.content = "";
        this.document = null;
        this.pending = null;
        this.queue = Promise.resolve(true);
        this.timer = null;
    }

    key(id) { return `academic-writer:unsaved-draft:${id}`; }

    async load(id) {
        const result = await this.request(`/api/projects/${encodeURIComponent(id)}/draft`);
        if (result.__error) throw new Error(result.__error);
        let recovered = null;
        try { recovered = this.storage.getItem(this.key(id)); } catch (_) { /* server remains authoritative */ }
        this.projectId = id;
        this.content = result.content || "";
        this.document = result.document || null;
        this.pending = null;
        if (recovered !== null && recovered !== this.content) {
            this.change(recovered);
            this.status("Yerel taslak kurtarıldı; kaydediliyor…");
        } else {
            this.status("Kaydedildi");
        }
        return this.content;
    }

    change(content) {
        if (!this.projectId || content === this.content) return;
        this.content = content;
        this.pending = { id: this.projectId, content };
        try {
            this.storage.setItem(this.key(this.projectId), content);
            this.status("Kaydedilmedi");
        } catch (_) {
            this.status("Yerel yedek yazılamadı; sunucu kaydı bekleniyor");
        }
        clearTimeout(this.timer);
        this.timer = setTimeout(() => this.flush(), this.delay);
    }

    async flush() {
        clearTimeout(this.timer);
        const snapshot = this.pending;
        if (!snapshot) return this.queue;
        this.pending = null;
        this.queue = this.queue.then(async () => {
            this.status("Kaydediliyor…");
            let result;
            try {
                result = await this.request(`/api/projects/${encodeURIComponent(snapshot.id)}/draft`, {
                    method: "POST", body: { content: snapshot.content },
                });
            } catch (error) { result = { __error: error.message }; }
            if (result.__error) {
                if (!this.pending && this.projectId === snapshot.id && this.content === snapshot.content) {
                    this.pending = snapshot;
                }
                this.status("Kayıt başarısız — yeniden denemek için tıklayın");
                return false;
            }
            this.document = result.document || this.document;
            try {
                if (this.storage.getItem(this.key(snapshot.id)) === snapshot.content) {
                    this.storage.removeItem(this.key(snapshot.id));
                }
            } catch (_) { /* retained recovery copy is harmless */ }
            if (!this.pending) this.status("Kaydedildi");
            return true;
        });
        return this.queue;
    }
}

if (typeof module !== "undefined") module.exports = { DraftStore };
