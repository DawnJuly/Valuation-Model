package cn.valuation;

import java.io.ByteArrayInputStream;
import java.io.IOException;
import java.io.InputStream;
import java.util.zip.ZipInputStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.time.Duration;
import java.util.zip.GZIPOutputStream;
import org.springframework.core.io.ClassPathResource;
import org.springframework.web.servlet.config.annotation.ResourceHandlerRegistry;
import org.springframework.web.servlet.config.annotation.WebMvcConfigurer;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;
import org.springframework.context.ConfigurableApplicationContext;
import org.springframework.http.*;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.server.ResponseStatusException;

@SpringBootApplication
@RestController
public class Dashboard implements WebMvcConfigurer {
    private final SnapshotStore store;
    private final Path workbook;
    private final Path klines;
    private record Chart(byte[] content, String tag) {}
    private record Asset(byte[] content, byte[] gzip, String tag, MediaType type) {}
    private final java.util.Map<Path, Chart> charts = java.util.Collections.synchronizedMap(
            new java.util.LinkedHashMap<Path, Chart>(16, .75f, true) {
                @Override protected boolean removeEldestEntry(java.util.Map.Entry<Path, Chart> entry) {
                    return size() > 16;
                }
            });
    // Vite 产物 Immutable，进程内缓存压缩结果，避免每个请求重复压缩同一份资源。
    private final java.util.concurrent.ConcurrentHashMap<String, Asset> assets = new java.util.concurrent.ConcurrentHashMap<>();
    private final java.util.Map<String, MediaType> assetTypes = java.util.Map.of(
            "js", MediaType.parseMediaType("text/javascript;charset=UTF-8"),
            "css", MediaType.parseMediaType("text/css;charset=UTF-8"),
            "svg", MediaType.parseMediaType("image/svg+xml"),
            "png", MediaType.IMAGE_PNG,
            "woff2", MediaType.parseMediaType("font/woff2"),
            "json", MediaType.APPLICATION_JSON,
            "map", MediaType.APPLICATION_JSON);

    public Dashboard(@Value("${valuation.root}") String root) {
        Path base = Path.of(root).toAbsolutePath().normalize();
        store = new SnapshotStore(base.resolve("模型/数据/model.json"));
        klines = base.resolve("采集/数据/采集缓存/kline");
        workbook = base.resolve("投资优先级与估值模型.xlsx");
    }

    @org.springframework.context.event.EventListener(org.springframework.boot.context.event.ApplicationStartedEvent.class)
    void prepareSnapshot() {
        // 在浏览器请求前完成首轮解析，文件修复后接口会按文件标识重新加载。
        try {
            store.current();
        } catch (IOException | IllegalArgumentException e) {
            org.slf4j.LoggerFactory.getLogger(Dashboard.class).warn("模型快照预读失败", e);
        }
    }

    public static void main(String[] args) {
        ConfigurableApplicationContext context = SpringApplication.run(Dashboard.class, args);
        // 构建脚本用该开关做一次正常退出的预热运行，以生成 AppCDS 归档；正常服务不设置此属性。
        if (Boolean.getBoolean("valuation.exitAfterReady")) System.exit(0);
    }

    @Override
    public void addResourceHandlers(ResourceHandlerRegistry registry) {
        // Vite generates a new file name whenever an asset changes. The HTML always revalidates.
        registry.addResourceHandler("/assets/**").addResourceLocations("classpath:/static/assets/")
                .setCacheControl(CacheControl.maxAge(Duration.ofDays(365)).cachePublic().immutable());
    }

    static boolean acceptsGzip(String encodings) {
        for (String token : encodings.split(",")) {
            String[] parts = token.split(";", 2);
            if (!parts[0].trim().equalsIgnoreCase("gzip")) continue;
            if (parts.length == 1) return true;
            return parts[1].trim().matches("(?i)q *= *(1(?:[.]0{0,3})?|0[.]0{0,2}[1-9][0-9]{0,2})");
        }
        return false;
    }

    static byte[] gzip(byte[] content) throws IOException {
        var out = new java.io.ByteArrayOutputStream(Math.max(64, content.length / 3));
        try (var gz = new GZIPOutputStream(out)) { gz.write(content); }
        return out.toByteArray();
    }

    @GetMapping("/assets/{name}")
    ResponseEntity<byte[]> asset(@PathVariable String name,
            @RequestHeader(name = HttpHeaders.ACCEPT_ENCODING, defaultValue = "") String encodings) throws IOException {
        if (!name.matches("[A-Za-z0-9][A-Za-z0-9_.-]*") || name.contains("..")) throw new ResponseStatusException(HttpStatus.NOT_FOUND);
        var asset = assets.get(name);
        if (asset == null) {
            try (InputStream input = new ClassPathResource("static/assets/" + name).getInputStream()) {
                byte[] content = input.readAllBytes();
                var suffix = name.substring(name.lastIndexOf('.') + 1).toLowerCase();
                asset = new Asset(content, gzip(content), "\"" + org.springframework.util.DigestUtils.md5DigestAsHex(content) + "\"",
                        assetTypes.getOrDefault(suffix, MediaType.APPLICATION_OCTET_STREAM));
                if (assets.size() < 128) assets.put(name, asset);
            } catch (IOException e) {
                throw new ResponseStatusException(HttpStatus.NOT_FOUND);
            }
        }
        var response = ResponseEntity.ok().contentType(asset.type())
                .cacheControl(CacheControl.maxAge(Duration.ofDays(365)).cachePublic().immutable())
                .eTag(asset.tag()).varyBy(HttpHeaders.ACCEPT_ENCODING);
        if (acceptsGzip(encodings))
            return response.header(HttpHeaders.CONTENT_ENCODING, "gzip").body(asset.gzip());
        return response.body(asset.content());
    }

    @Value("${valuation.instance:}")
    private String instance;

    @GetMapping(value="/api/instance", produces=MediaType.TEXT_PLAIN_VALUE)
    String instance() {
        return instance;
    }

    @GetMapping("/api/model")
    ResponseEntity<byte[]> model(@RequestHeader(name = HttpHeaders.ACCEPT_ENCODING, defaultValue = "") String encodings) {
        try {
            var data = store.current();
            var response = ResponseEntity.ok().contentType(MediaType.APPLICATION_JSON)
                    .cacheControl(CacheControl.noCache()).eTag(data.tag()).varyBy(HttpHeaders.ACCEPT_ENCODING);
            if (acceptsGzip(encodings))
                return response.header(HttpHeaders.CONTENT_ENCODING, "gzip").body(data.gzip());
            return response.body(data.bytes());
        } catch (IOException | IllegalArgumentException e) {
            throw new ResponseStatusException(HttpStatus.SERVICE_UNAVAILABLE, "估值快照不可用", e);
        }
    }

    @GetMapping("/api/kline/{code}")
    ResponseEntity<byte[]> kline(@PathVariable String code) throws IOException {
        if (!code.matches("[0-9]{6}[.](SH|SZ|BJ)")) throw new ResponseStatusException(HttpStatus.NOT_FOUND);
        return chartFile(klines.resolve(code + ".json.gz"));
    }

    @GetMapping("/api/ex-rights")
    ResponseEntity<byte[]> exRights() throws IOException {
        return chartFile(klines.resolve("除权参考.json.gz"));
    }

    private ResponseEntity<byte[]> chartFile(Path path) throws IOException {
        if (!Files.isRegularFile(path, LinkOption.NOFOLLOW_LINKS)) return ResponseEntity.noContent().build();
        // 文件可能在同一秒内被等长修订。用实际返回的压缩内容生成 ETag。
        byte[] body = Files.readAllBytes(path);
        // 逐字节核对，等长、同时间戳、原地改写也不能沿用旧 ETag。
        var chart = charts.get(path);
        if (chart == null || !java.util.Arrays.equals(chart.content(), body)) {
            chart = new Chart(body, org.springframework.util.DigestUtils.md5DigestAsHex(body));
            if (body.length <= 1024 * 1024) charts.put(path, chart);
        }
        var tag = chart.tag();
        return ResponseEntity.ok().cacheControl(CacheControl.noCache())
                .eTag(tag)
                .header(HttpHeaders.CONTENT_ENCODING, "gzip")
                .contentType(MediaType.APPLICATION_JSON).body(body);
    }

    @GetMapping("/api/workbook")
    ResponseEntity<byte[]> workbook() {
        if (!Files.isRegularFile(workbook)) throw new ResponseStatusException(HttpStatus.NOT_FOUND);
        // 读取和返回同一份内容，防止核对后文件被下一次发布替换。
        byte[] body;
        try {
            var snapshot = store.current();
            body = Files.readAllBytes(workbook);
            if (!matchesSnapshot(body, snapshot.snapshotId()) || store.current() != snapshot)
                throw new IOException("工作簿与估值快照未同步");
        } catch (IOException | IllegalArgumentException e) {
            throw new ResponseStatusException(HttpStatus.SERVICE_UNAVAILABLE, "工作簿与估值快照不可同时验证", e);
        }
        var name = ContentDisposition.attachment()
                .filename(workbook.getFileName().toString(), StandardCharsets.UTF_8).build();
        return ResponseEntity.ok().cacheControl(CacheControl.noStore())
                .header(HttpHeaders.CONTENT_DISPOSITION, name.toString())
                .contentType(MediaType.parseMediaType("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"))
                .body(body);
    }

    private static boolean matchesSnapshot(byte[] body, String identifier) throws IOException {
        try (var zip = new ZipInputStream(new ByteArrayInputStream(body))) {
            for (var entry = zip.getNextEntry(); entry != null; entry = zip.getNextEntry()) {
                if (entry.getName().equals("docProps/core.xml")) {
                    var metadata = new String(zip.readNBytes(65536), StandardCharsets.UTF_8);
                    return metadata.contains(">" + identifier + "</dc:identifier>");
                }
            }
        }
        return false;
    }
}
