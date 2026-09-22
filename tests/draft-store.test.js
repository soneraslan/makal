const { test } = require('node:test');
const assert = require('node:assert/strict');
const { DraftStore } = require('../frontend/draft-store');

function setup(request) {
    const data = new Map();
    const store = new DraftStore({ request, delay: 60000, storage: {
        getItem: key => data.has(key) ? data.get(key) : null,
        setItem: (key, value) => data.set(key, value),
        removeItem: key => data.delete(key),
    }});
    return { store, data };
}

test('writes finish in order and remain bound to the original project', async () => {
    const writes = [];
    let release;
    const { store } = setup(async (path, options) => {
        if (!options) return { content: '' };
        if (options.body.content === 'first') await new Promise(r => { release = r; });
        writes.push([path, options.body.content]);
        return {};
    });
    await store.load('a');
    store.change('first');
    const first = store.flush();
    await Promise.resolve();
    store.change('second');
    const second = store.flush();
    release();
    await Promise.all([first, second]);
    await store.load('b');
    store.change('third');
    await store.flush();
    assert.deepEqual(writes, [
        ['/api/projects/a/draft', 'first'], ['/api/projects/a/draft', 'second'],
        ['/api/projects/b/draft', 'third'],
    ]);
});

test('failure preserves recovery data and supports retry', async () => {
    let fail = true;
    const { store, data } = setup(async (path, options) =>
        !options ? { content: 'saved' } : fail ? { __error: 'offline' } : {});
    await store.load('a');
    store.change('unsaved');
    assert.equal(await store.flush(), false);
    assert.equal(data.get(store.key('a')), 'unsaved');
    assert.ok(store.pending);
    fail = false;
    assert.equal(await store.flush(), true);
    assert.equal(data.has(store.key('a')), false);
});

test('empty unsaved document is recovered after reload', async () => {
    const { store, data } = setup(async () => ({ content: 'old text' }));
    data.set(store.key('a'), '');
    assert.equal(await store.load('a'), '');
    assert.equal(store.pending.content, '');
    await store.flush();
});
