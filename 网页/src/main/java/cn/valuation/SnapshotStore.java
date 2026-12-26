package cn.valuation;

import com.fasterxml.jackson.databind.*;
import com.fasterxml.jackson.databind.node.*;
import java.io.IOException;
import java.nio.file.*;
import java.nio.file.attribute.*;
import java.util.*;
import org.springframework.util.DigestUtils;

/** Only published fields are exposed. A complete projection is swapped in after validation. */
final class SnapshotStore {
    private static final ObjectMapper JSON = new ObjectMapper()
            .enable(DeserializationFeature.FAIL_ON_TRAILING_TOKENS);
    private static final List<String> FIELDS = List.of(("""
            code name sector track date period notice price market pe pb pe_pos pb_pos pe_start pb_start
            pe_n pb_n roe gross div_yield dps cfo_per_share fcf rev parent score score_base full_rank
            selected rank fair_gap price_status val_stress val_central_final val_recovery val_note
            valuation_conflict valuation_disagreement dividend_quality_label dividend_quality_note
            dividend_5y payout_avg payout_cum dividend_streak dividend_cash_yield_5y dividend_penalty
            bonus ah_bonus ah_spread ah_tier leader_bonus leader_status buyback_bonus penalty risk_note
            cycle_reason moat weight_present pdf val_partial
            """).trim().split("\\s+"));

    record Payload(byte[] bytes, String tag) {}
    private record Stamp(FileTime modified, long size, Object key) {}
    private final Path file;
    private Stamp stamp;
    private Payload cached;

    SnapshotStore(Path file) { this.file = file; }

    private Stamp stamp() throws IOException {
        var attributes = Files.readAttributes(file, BasicFileAttributes.class);
        return new Stamp(attributes.lastModifiedTime(), attributes.size(), attributes.fileKey());
    }

    synchronized Payload current() throws IOException {
        var next = stamp();
        if (!next.equals(stamp)) {
            var fresh = project(Files.readAllBytes(file));
            if (!next.equals(stamp())) throw new IOException("快照正在替换");
            stamp = next;
            cached = fresh;
        }
        return cached;
    }

    static Payload project(byte[] source) throws IOException {
        JsonNode model = JSON.readTree(source);
        var out = JSON.createObjectNode();
        for (String key : List.of("asof", "periods", "selection", "risk_settings", "factor_ids",
                "factors", "industry_valuation", "sectors", "ah_policy", "leader_policy"))
            out.set(key, model.required(key));
        out.set("percentileSource", model.path("valuation_percentiles").path("official").path("source"));
        var stocks = out.putArray("stocks");
        var histories = new HashMap<String, ArrayNode>();
        var ranks = new HashSet<Integer>();
        int size = model.required("stocks").size();
        if (size == 0 || !model.path("stocks").isArray() ||
                model.path("factors").size() != model.path("factor_ids").size())
            throw new IOException("快照结构不完整");
        for (JsonNode s : model.get("stocks")) {
            String code = s.required("code").asText();
            int rank = s.required("full_rank").asInt();
            if (!code.matches("[0-9]{6}\\.(SH|SZ|BJ)") || histories.containsKey(code)
                    || !s.path("date").equals(model.get("asof")) || !s.path("score").isNumber()
                    || !s.path("selected").isBoolean() || !s.path("price").isNumber()
                    || !model.path("industry_valuation").has(s.path("sector").asText())
                    || rank < 1 || rank > size || !ranks.add(rank))
                throw new IOException("快照公司、日期或排名异常 " + code);
            ObjectNode row = stocks.addObject();
            for (String key : FIELDS) row.set(key, s.path(key));
            for (JsonNode id : model.get("factor_ids")) {
                String key = "factor" + id.asInt();
                row.set(key, s.path(key));
            }
            histories.put(code, row.putArray("history"));
        }
        for (JsonNode h : model.required("history")) {
            ArrayNode series = histories.get(h.path(0).asText());
            if (series != null && h.path(3).isNumber()
                    && h.path(2).asText().compareTo(model.get("asof").asText()) <= 0)
                series.addArray().add(h.get(2)).add(h.get(3));
        }
        byte[] bytes = JSON.writeValueAsBytes(out);
        return new Payload(bytes, "W/\"" + DigestUtils.md5DigestAsHex(bytes) + "\"");
    }
}
