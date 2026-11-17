// 뷰어십(시청자 수 × 방송 초)을 잰다. 1분마다 받는 SOOP 전체 방송 목록의 시청자 수에 앞 수집부터 지난 시간을 곱해
// 상태 파일에 쌓고, 15분마다 DB(viewership_monthly)에 더한다. 명단에 없는 사람도 재 두어 나중에 추가돼도 그달 값이 있다.
import { mkdir, readFile, rename, writeFile } from 'node:fs/promises';
import { dirname } from 'node:path';

const MINUTE = 60 * 1000;
// 이보다 오래 비었으면(서버 멈춤) 그 사이는 재지 못한 것으로 보고 한 주기만 친다
const MAX_STEP_MS = 3 * MINUTE;
// 매시 10·25·40·55분에 보낸다(refresh.yml이 13·43분, 하루 마감이 23:57에 읽는다)
const slotOf = now => Math.floor((now - 10 * MINUTE) / (15 * MINUTE));
// 한국 시간으로 그달 1일
const monthOf = now => new Date(now + 9 * 60 * MINUTE).toISOString().slice(0, 7) + '-01';

const emptyTotals = month => ({ month, since: null, until: null, covered: 0, totals: {} });

export function newState() {
    return { last: null, slot: null, current: emptyTotals(null), pending: [] };
}

// 쌓은 것을 보낼 묶음으로 바꾼다. id가 같은 묶음은 DB가 한 번만 더한다.
function closeBatch(state) {
    const { current } = state;
    if (current.since !== null) state.pending.push({ id: `${current.month}:${current.until}`, ...current });
    state.current = emptyTotals(current.month);
}

// viewers: [아이디, 시청자 수] 목록
export function addSample(state, viewers, now) {
    const gap = state.last === null ? 0 : now - state.last;
    const step = gap > 0 && gap <= MAX_STEP_MS ? gap : MINUTE;
    const month = monthOf(now);
    if (state.current.month !== month) {
        closeBatch(state);
        state.current = emptyTotals(month);
    }
    const { current } = state;
    current.since ??= now - step;
    current.until = now;
    current.covered += Math.round(step / 1000);
    for (const [id, count] of viewers) {
        const key = String(id).trim().toLowerCase();
        if (key && count > 0) current.totals[key] = (current.totals[key] || 0) + Math.round((count * step) / 1000);
    }
    state.last = now;
}

// 못 보낸 묶음이 있으면 새로 닫지 않고 계속 쌓는다(DB가 오래 안 되어도 묶음이 늘지 않는다).
export async function flush(state, rpc, now, save) {
    const slot = slotOf(now);
    if (!state.pending.length) {
        if (state.slot === slot) return 0;
        closeBatch(state);
        await save(state);
    }
    let sent = 0;
    while (state.pending.length) {
        const batch = state.pending[0];
        await rpc('add_viewership', {
            p_month: batch.month,
            p_batch: batch.id,
            p_since: new Date(batch.since).toISOString(),
            p_until: new Date(batch.until).toISOString(),
            p_covered: batch.covered,
            p_rows: batch.totals,
        });
        state.pending.shift();
        sent += Object.keys(batch.totals).length;
        await save(state);
    }
    state.slot = slot;
    await save(state);
    return sent;
}

export async function loadState(path) {
    try {
        return JSON.parse(await readFile(path, 'utf8'));
    } catch (e) {
        if (e.code === 'ENOENT') return newState();
        throw e;
    }
}

// 쓰다가 멈춰도 앞 파일이 남게 새 파일을 쓴 뒤 바꾼다
export async function saveState(path, state) {
    await mkdir(dirname(path), { recursive: true });
    await writeFile(`${path}.tmp`, JSON.stringify(state));
    await rename(`${path}.tmp`, path);
}
