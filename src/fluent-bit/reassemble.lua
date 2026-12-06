-- =============================================================================
-- DataPower API Telemetry - file mode chunk reassembly (Fluent Bit Lua filter)
--
-- telemetry_response.js splits each record into numbered F5_TELEMETRY_CHUNK log
-- lines (DataPower truncates log messages at about 2,048 characters). This filter
-- holds the chunks of a record until all have arrived, then emits one record
-- { log = <json> }. Incomplete sets are discarded after TTL seconds.
--
-- SPDX-License-Identifier: Apache-2.0
-- =============================================================================
local pending = {}
local TTL = 60

function reassemble(tag, timestamp, record)
    local cid, seq, total = record["cid"], tonumber(record["seq"]), tonumber(record["total"])
    if not cid or not seq or not total then
        return -1, timestamp, record
    end

    local now = os.time()
    for k, v in pairs(pending) do
        if now - v.t > TTL then pending[k] = nil end
    end

    local e = pending[cid]
    if not e then
        e = { t = now, n = 0, parts = {} }
        pending[cid] = e
    end
    if not e.parts[seq] then
        e.parts[seq] = record["piece"]
        e.n = e.n + 1
    end

    if e.n < total then
        return -1, timestamp, record
    end

    pending[cid] = nil
    return 1, timestamp, { log = table.concat(e.parts) }
end
