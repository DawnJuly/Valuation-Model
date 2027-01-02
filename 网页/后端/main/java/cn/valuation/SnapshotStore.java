package cn.valuation;

import com.fasterxml.jackson.databind.*;
import com.fasterxml.jackson.databind.node.*;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.util.zip.GZIPOutputStream;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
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
            code name sector track date period notice price market pe pb em_pe em_pb pe_pos pb_pos pe_start pb_start
            pe_n pb_n peg roe roa gross div_yield div_year div_cash div_count div_yield_3y dps shares leverage bps cfo cfo_per_share fcf rev parent adj score full_rank
            selected rank global_rank price_status fair_plo fair_phi val_stress val_central_final val_recovery val_note central_dcf terminal_share_equity_lo
            valuation_conflict valuation_disagreement dividend_quality_label dividend_quality_note
            dividend_5y payout_avg payout_cum dividend_streak dividend_cash_yield_5y
            ah_spread ah_tier leader_status risk_note
            cycle_reason moat moat_dimensions pe_fallback valuation_source weight_present pdf val_partial period_status publication_hold
            score_base bonus ah_bonus leader_bonus buyback_bonus penalty dividend_penalty
            eligible eligibility_reasons dividend_window pe_pos_source pb_pos_source pe_end pb_end
            """).trim().split("\\s+"));

    record Payload(byte[] bytes, byte[] gzip, String tag, String snapshotId) {}

    private static String snapshotId(byte[] raw) {
        try {
            return "urn:sha256:" + HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(raw));
        } catch (NoSuchAlgorithmException e) {
            throw new IllegalStateException(e);
        }
    }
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

    // Fail closed on malformed holds, and never expose residual estimates from a withheld row.
    private static void applyPublicationPolicy(JsonNode source, ObjectNode row) throws IOException {
        if (source.has("publication_hold") && !source.path("publication_hold").isTextual())
            throw new IOException("无效的暂停发布标记");
        if (source.has("eligible") && (!source.get("eligible").isBoolean()
                || !source.path("eligibility_reasons").isArray()))
            throw new IOException("入选资格字段不完整");
        for (JsonNode reason : source.path("eligibility_reasons"))
            if (!reason.isTextual()) throw new IOException("无效的入选说明");
        if (!source.path("publication_hold").asText("").isEmpty()) {
            for (String key : List.of("fair_plo", "fair_phi", "val_stress", "val_central_final", "val_recovery", "central_gap",
                    "central_dcf", "terminal_share_equity_lo", "val_note", "valuation_conflict", "valuation_disagreement"))
                row.putNull(key);
            row.put("price_status", "暂停估值");
            row.put("eligible", false);
            row.put("selected", false);
            row.putNull("rank");
            row.putNull("global_rank");
        } else if (source.has("eligible") && !source.get("eligible").booleanValue()) {
            if (source.get("selected").booleanValue() || !source.path("rank").isNull())
                throw new IOException("不合格公司占用行业名额");
        }
    }

    private static int[] factorWeights(JsonNode model) throws IOException {
        var ids = model.get("factor_ids");
        int[] weights = new int[ids.size()];
        Arrays.fill(weights, -1);
        long total = 0;
        for (int i = 0; i < ids.size(); i++) {
            var key = ids.get(i);
            int id = key.asInt(-1);
            var definition = model.get("factors").path(i);
            var weight = definition.path(1);
            if (!key.isInt() || id < 0 || id >= weights.length || weights[id] != -1
                    || !weight.isInt() || weight.intValue() < 0 || !definition.path(0).isTextual())
                throw new IOException("评分因子编号或权重无效");
            weights[id] = weight.intValue();
            total += weights[id];
        }
        if (total != 100) throw new IOException("因子权重合计不为 100");
        return weights;
    }

    private static void validateScore(JsonNode s, int[] weights) throws IOException {
        int present = 0;
        double sum = 0;
        for (int i = 0; i < weights.length; i++) {
            var value = s.path("factor" + i);
            if (value.isNull() || value.isMissingNode()) continue;
            if (!finite(value) || value.doubleValue() < 0 || value.doubleValue() > 100)
                throw new IOException("因子得分无效 " + s.get("code"));
            sum += weights[i] * value.doubleValue();
            present += weights[i];
        }
        if (present == 0 || !s.path("weight_present").isInt() || present != s.get("weight_present").intValue()
                || !finite(s.path("score_base")) || Math.abs(sum / present - s.get("score_base").asDouble()) > 1e-10)
            throw new IOException("加权得分与因子不符 " + s.get("code"));
        double score = sum / present;
        for (String key : List.of("bonus", "ah_bonus", "buyback_bonus", "leader_bonus", "penalty")) {
            if (!meetsFloor(s, key, 0)) throw new IOException("无效加减分 " + key);
            score += ("penalty".equals(key) ? -1 : 1) * s.get(key).asDouble();
        }
        if (!meetsFloor(s, "dividend_penalty", 0)
                || s.get("dividend_penalty").asDouble() > s.get("penalty").asDouble()
                || !Double.isFinite(score)
                || Math.abs(Math.max(0, Math.min(100, score)) - s.get("score").asDouble()) > 1e-10)
            throw new IOException("综合得分与调整项不符 " + s.get("code"));
    }

    private static boolean meetsFloor(JsonNode stock, String key, double floor) {
        return finite(stock.path(key)) && stock.get(key).asDouble() >= floor;
    }

    private static boolean financialBuffer(JsonNode s) {
        if (!s.path("financial_pass").isBoolean() || !s.path("financial_pass").asBoolean()) return false;
        return switch(s.path("sector").asText()) {
            case "银行" -> meetsFloor(s,"capital",.08) && meetsFloor(s,"provision",1.5)
                    && meetsFloor(s,"npl",0) && s.get("npl").asDouble() <= .02;
            case "保险" -> meetsFloor(s,"core_solvency",1) && meetsFloor(s,"f2_solvency",1.5)
                    && meetsFloor(s,"f2_group_solvency",1.5);
            case "证券" -> {
                var ratios = s.path("broker_ratios");
                boolean ok = ratios.isArray() && ratios.size()==4;
                for (int i=0; ok && i<4; i++) {
                    ok = finite(ratios.get(i)) && ratios.get(i).asDouble() >= (i==1 ? .08 : 1);
                }
                yield ok;
            }
            default -> false;
        };
    }

    private static void validateEvidence(JsonNode s, String asof) throws IOException {
        if (!s.path("publication_hold").asText("").isEmpty()) return;
        String code = s.get("code").asText();
        String period = tradingDate(s.path("period")), notice = tradingDate(s.path("notice"));
        if (period.compareTo(notice) > 0 || notice.compareTo(asof) > 0)
            throw new IOException("披露日期越界 " + code);
        boolean eligible = s.path("eligible").asBoolean();
        boolean financial = Set.of("银行", "保险", "证券").contains(s.path("sector").asText());
        double cap = s.path("market").asDouble(-1);
        if (s.hasNonNull("div_yield")) {
            double yield = s.path("div_yield").asDouble();
            int end = s.path("div_year").asInt();
            int year = Integer.parseInt(asof.substring(0, 4));
            double points = Math.min(100, Math.max(0, (yield - .03) * 2000));
            if (!meetsFloor(s, "div_cash", 0) || !(cap > 0) || !finite(s.path("market"))
                    || !finite(s.path("div_yield")) || !finite(s.path("factor4"))
                    || !s.path("div_year").isInt() || end >= year || end < year - 2
                    || Math.abs(s.get("div_cash").asDouble() / cap - yield) > 1e-12
                    || Math.abs(s.get("factor4").asDouble() - points) > 1e-9)
                throw new IOException("年度现金分红、收益率或评分不一致 " + code);
        }
        boolean capOk = finite(s.path("market")) && switch (s.path("sector").asText()) {
            case "银行" -> cap > 2000;
            case "保险", "证券" -> cap > 1000;
            default -> cap >= 500;
        };
        if (eligible && (!capOk || s.path("income_review").asBoolean()
                || (financial ? !financialBuffer(s)
                              : !meetsFloor(s, "ocf_per_share", 0) || !meetsFloor(s, "gross", .25))))
            throw new IOException("入选公司未通过财务门槛 " + code);
        if ("估值缺失".equals(s.path("price_status").asText()) && !eligible) return;
        double lo = s.path("fair_plo").asDouble(), hi = s.path("fair_phi").asDouble();
        double center = s.path("val_central_final").asDouble(), price = s.get("price").asDouble();
        var dcf = s.path("central_dcf");
        if (!dcf.isMissingNode() && !dcf.isNull()) {
            for (String key : List.of("explicit", "terminal", "bridge", "rate", "growth", "years"))
                if (!finite(dcf.path(key))) throw new IOException("中性现金流字段缺失 " + code);
            double terminal = dcf.get("terminal").asDouble();
            double equity = dcf.get("explicit").asDouble() + terminal + dcf.get("bridge").asDouble();
            var economic = s.path("forecast_inputs").path("economic_minority");
            double parentShare = economic.isObject() && finite(economic.path("share"))
                    ? 1 - economic.get("share").asDouble() : 1.0;
            if (!Double.isFinite(equity) || Math.abs(Math.max(0, equity) - center) > 1e-8 * Math.max(1, center)
                    || dcf.get("rate").asDouble() - dcf.get("growth").asDouble() < .02 - 1e-12
                    || (center > 0 && terminal > 0 && (!finite(s.path("terminal_share_equity_lo"))
                    || Math.abs(s.get("terminal_share_equity_lo").asDouble() * center - terminal * parentShare)
                        > 1e-8 * Math.max(1, terminal))))
                throw new IOException("中性现金流拆解与股权价值不一致 " + code);
        }
        String status = price < lo ? "低于区间" : price > hi ? "高于区间" : "区间内";
        if (!meetsFloor(s, "fair_plo", 0) || !finite(s.path("fair_phi"))
                || !finite(s.path("val_central_final")) || !Double.isFinite(center/price)
                || lo > center || center > hi || !status.equals(s.path("price_status").asText())
                || s.path("val_partial").asBoolean())
            throw new IOException("情景区间或价格状态异常 " + code);
    }

    // 排名以未经展示舍入的分数为准。行业名次只属于合格企业，研究池名次只属于入选企业。
    private static void checkRanks(List<JsonNode> ordered, JsonNode policy) throws IOException {
        int small = policy.path("small_threshold").asInt(-1);
        int limit = policy.path("small_limit").asInt(-1);
        int cap = policy.path("cap").asInt(-1);
        double ratio = policy.path("ratio").asDouble(-1);
        if (!policy.path("small_threshold").isInt() || !policy.path("small_limit").isInt()
                || !policy.path("cap").isInt() || !finite(policy.path("ratio"))
                || small < 0 || limit < 0 || cap < 0 || !(ratio >= 0 && ratio <= 1) || !finite(policy.path("min_score")))
            throw new IOException("行业名额参数无效");
        var totals = new HashMap<String,Integer>();
        for (JsonNode s : ordered) {
            if (!s.path("eligible").isBoolean())
                throw new IOException("缺少入选资格 " + s.get("code"));
            if (s.get("eligible").asBoolean()) {
                if (!s.path("eligibility_reasons").isEmpty() || s.get("score").asDouble() < policy.get("min_score").asDouble()
                        || s.path("val_partial").asBoolean() || !finite(s.path("val_central_final"))
                        || !Set.of("达标", "未达标").contains(s.path("dividend_quality_label").asText(""))
                        || !finite(s.path("factor13")) || !finite(s.path("div_yield")) || s.get("div_yield").asDouble() < .03)
                    throw new IOException("资格与估值或分红不符 " + s.get("code"));
                totals.merge(s.get("sector").asText(), 1, Integer::sum);
            }
        }
        var sectorRanks = new HashMap<String,Integer>();
        int pool = 0;
        for (JsonNode s : ordered) {
            String sector = s.get("sector").asText();
            int n = totals.getOrDefault(sector, 0);
            int quota = Math.min(cap, n <= small ? limit : (int)Math.ceil(n * ratio));
            boolean eligible = s.get("eligible").asBoolean();
            int rank = eligible ? sectorRanks.merge(sector, 1, Integer::sum) : 0;
            if (eligible && (!s.path("rank").isInt() || s.get("rank").asInt() != rank))
                throw new IOException("行业名次错误 " + s.get("code"));
            boolean selected = eligible && rank <= quota;
            if (selected != s.get("selected").asBoolean())
                throw new IOException("入选名单与行业名额不符 " + s.get("code"));
            JsonNode published = s.path("global_rank");
            if (selected ? (!published.isInt() || published.asInt() != ++pool)
                         : (!published.isNull() && !published.isMissingNode()))
                throw new IOException("研究池名次错误 " + s.get("code"));
        }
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
        int[] weights = factorWeights(model);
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
            validateScore(s, weights);
            validateEvidence(s, asof);
            ObjectNode row = stocks.addObject();
            for (String key : FIELDS) row.set(key, s.path(key));
            for (JsonNode id : model.get("factor_ids")) {
                String key = "factor" + id.asInt();
                row.set(key, s.path(key));
            }
            applyPublicationPolicy(s, row);
            var central = row.path("val_central_final");
            if (!finite(central) || central.asDouble() < 0 || s.path("val_partial").asBoolean()
                    || "估值缺失".equals(row.path("price_status").asText())) {
                row.putNull("central_dcf");
                row.putNull("terminal_share_equity_lo");
                row.putNull("central_gap");
            } else {
                double gap = central.asDouble() / s.get("price").asDouble() - 1;
                if (Double.isFinite(gap)) row.put("central_gap", gap);
                else row.putNull("central_gap");
            }
            histories.put(code, row.putArray("history"));
        }
        // A permutation can still put the wrong company first. Compare raw scores before display rounding.
        var ordered = new ArrayList<JsonNode>();
        stocks.forEach(ordered::add);
        ordered.sort(Comparator.comparingDouble((JsonNode s)->s.get("score").asDouble()).reversed()
                .thenComparing(s -> s.get("code").asText()));
        for (int i=0; i<ordered.size(); i++) {
            if (ordered.get(i).get("full_rank").asInt()!=i+1)
                throw new IOException("排名与未舍入得分不一致");
        }
        checkRanks(ordered, model.get("selection"));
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
        var compressed = new ByteArrayOutputStream(bytes.length / 4);
        try (var gzip = new GZIPOutputStream(compressed)) {
            gzip.write(bytes);
        }
        return new Payload(bytes, compressed.toByteArray(), "W/\"" + DigestUtils.md5DigestAsHex(bytes) + "\"", snapshotId(source));
    }
}
