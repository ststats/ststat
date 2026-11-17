import assert from 'node:assert/strict';
import { mkdtemp, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import test from 'node:test';
import { addSample, flush, loadState, newState, saveState } from '../live/viewership.mjs';

const at = text => Date.parse(text + '+09:00');
const noSave = async () => {};

test('시청자 수에 지난 시간을 곱해 쌓고, 오래 비면 한 주기만 친다', () => {
    const s = newState();
    addSample(s, [['Abc', 100]], at('2027-01-05T12:00:00'));
    addSample(
        s,
        [
            ['abc', 50],
            ['zero', 0],
        ],
        at('2027-01-05T12:01:30')
    );
    addSample(s, [['abc', 10]], at('2027-01-05T15:00:00'));
    assert.deepEqual(s.current.totals, { abc: 100 * 60 + 50 * 90 + 10 * 60 });
    assert.equal(s.current.covered, 60 + 90 + 60);
});

test('한국 시간으로 달이 바뀌면 앞달 묶음을 따로 보낸다', async () => {
    const s = newState();
    addSample(s, [['a', 10]], at('2026-12-31T23:59:00'));
    addSample(s, [['a', 20]], at('2027-01-01T00:00:00'));
    const sent = [];
    await flush(s, async (_, args) => sent.push(args), at('2027-01-01T00:10:00'), noSave);
    assert.deepEqual(
        sent.map(b => [b.p_month, b.p_rows]),
        [['2026-12-01', { a: 600 }]]
    );
    assert.deepEqual(s.current, {
        month: '2027-01-01',
        since: at('2026-12-31T23:59:00'),
        until: at('2027-01-01T00:00:00'),
        covered: 60,
        totals: { a: 1200 },
    });
});

test('보내기가 실패하면 같은 묶음을 다시 보내고 그동안 새 값은 계속 쌓는다', async () => {
    const s = newState();
    const t = at('2027-01-05T12:10:00');
    addSample(s, [['a', 10]], t);
    const ids = [];
    const fail = async (_, args) => {
        ids.push(args.p_batch);
        throw new Error('timeout');
    };
    await assert.rejects(flush(s, fail, t, noSave));
    addSample(s, [['a', 10]], t + 60000);
    await assert.rejects(flush(s, fail, t + 60000, noSave));
    assert.equal(s.pending.length, 1);
    const rows = [];
    const ok = async (_, args) => {
        ids.push(args.p_batch);
        rows.push(args.p_rows);
    };
    await flush(s, ok, t + 120000, noSave);
    assert.equal(new Set(ids).size, 1);
    assert.deepEqual(rows, [{ a: 600 }]);
    assert.deepEqual(s.current.totals, { a: 600 });
    // 같은 15분 칸에서는 다시 보내지 않는다
    assert.equal(await flush(s, ok, t + 180000, noSave), 0);
    assert.equal(await flush(s, ok, t + 15 * 60000, noSave), 1);
});

test('상태 파일은 없으면 새로 시작하고 저장한 대로 읽는다', async () => {
    const dir = await mkdtemp(join(tmpdir(), 'viewership-'));
    try {
        const path = join(dir, 'viewership.json');
        const s = await loadState(path);
        assert.deepEqual(s, newState());
        addSample(s, [['a', 10]], at('2027-01-05T12:00:00'));
        await saveState(path, s);
        assert.deepEqual(await loadState(path), s);
    } finally {
        await rm(dir, { recursive: true });
    }
});
