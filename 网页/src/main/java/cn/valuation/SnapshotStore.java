package cn.valuation;

import com.fasterxml.jackson.databind.*;
import com.fasterxml.jackson.databind.node.*;
import java.io.IOException;
import java.nio.file.*;
import java.nio.file.attribute.*;
import java.util.*;
import java.time.LocalDate;
import java.time.format.DateTimeParseException;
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

    private static String tradingDate(JsonNode node) throws IOException {
        String text = node.asText();
        try {
            if (text.length() == 10 && LocalDate.parse(text).toString().equals(text)) return text;
        } catch (DateTimeParseException ignored) {
            // Report malformed dates in the same way as any other invalid snapshot field.
        }
        throw new IOException("无效交易日");
    }

    private static boolean finite(JsonNode value) {
        return value.isNumber() && Double.isFinite(value.doubleValue());
    }

    static Payload project(byte[] source) throws IOException {
        JsonNode model = JSON.readTree(source);
        var out = JSON.createObjectNode();
        for (String key : List.of("asof", "periods", "selection", "risk_settings", "factor_ids",
                "factors", "industry_valuation", "sectors", "ah_policy", "leader_policy"))
            out.set(key, model.required(key));
        out.set("percentileSource", model.path("valuation_percentiles").path("official").path("source"));
        var stocks = out.putArray("stocks");
        String asof = tradingDate(model.path("asof"));
        var histories = new HashMap<String, ArrayNode>();
        var ranks = new HashSet<Integer>();
        int size = model.required("stocks").size();
        if (size == 0 || !model.path("stocks").isArray() || !model.path("history").isArray()
                || !model.path("factors").isArray() || model.path("factors").isEmpty()
                || !model.path("factor_ids").isArray() || !model.path("selection").isObject()
                || !model.path("periods").isObject() || !model.path("risk_settings").isObject()
                || model.path("factors").size() != model.path("factor_ids").size())
            throw new IOException("快照结构不完整");
        for (JsonNode s : model.get("stocks")) {
            String code = s.required("code").asText();
            int rank = s.required("full_rank").asInt();
            if (!code.matches("[0-9]{6}\\.(SH|SZ|BJ)") || histories.containsKey(code)
                    || !s.path("date").equals(model.get("asof")) || !finite(s.path("score"))
                    || s.path("score").asDouble() < 0 || s.path("score").asDouble() > 100
                    || !s.path("full_rank").isInt() || !s.path("selected").isBoolean()
                    || !finite(s.path("price")) || s.path("price").asDouble() <= 0
                    || !s.path("name").isTextual() || s.path("name").asText().isBlank()
                    || !model.path("industry_valuation").path(s.path("sector").asText()).isObject()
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
            String day = tradingDate(h.path(2));
            if (series == null || !finite(h.path(3)) || h.path(3).asDouble() <= 0 || day.compareTo(asof) > 0
                    || (!series.isEmpty() && series.get(series.size()-1).get(0).asText().substring(0,7)
                            .compareTo(day.substring(0,7)) >= 0))
                throw new IOException("月价序列缺失、跨期或重复");
            series.addArray().add(h.get(2)).add(h.get(3));
        }
        for (JsonNode row : stocks) {
            var series = row.get("history");
            var last = series.path(series.size()-1);
            if (!asof.equals(last.path(0).asText()) || row.get("price").asDouble() != last.path(1).asDouble())
                throw new IOException("历史末日与当期收盘不一致");
        }
        byte[] bytes = JSON.writeValueAsBytes(out);
        return new Payload(bytes, "W/\"" + DigestUtils.md5DigestAsHex(bytes) + "\"");
    }
}
