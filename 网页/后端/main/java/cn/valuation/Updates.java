package cn.valuation;

import jakarta.servlet.http.HttpServletRequest;
import java.io.*;
import java.net.InetAddress;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.UUID;
import java.time.Instant;
import java.util.Set;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.CopyOnWriteArraySet;
import org.springframework.web.servlet.mvc.method.annotation.SseEmitter;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.*;
import org.springframework.web.bind.annotation.*;

@RestController
@RequestMapping("/api/updates")
class Updates {
    record Job(String kind, String state, int percent, String message, long startedAt) {}
    private final Path root;
    private final String python;
    private final Set<SseEmitter> listeners = new CopyOnWriteArraySet<>();
    private Path decision;
    private volatile Job job = new Job("", "idle", 0, "", 0);

    Updates(@Value("${valuation.root}") String root, @Value("${valuation.python:}") String python) {
        this.root = Path.of(root).toAbsolutePath().normalize();
        Path local = this.root.resolve("网页/.venv/Scripts/python.exe");
        this.python = !python.isBlank() ? python : Files.isRegularFile(local) ? local.toString() : "python";
    }

    @GetMapping
    ResponseEntity<Job> status() {
        return ResponseEntity.ok().cacheControl(CacheControl.noStore()).body(job);
    }

    @GetMapping(value = "/stream", produces = MediaType.TEXT_EVENT_STREAM_VALUE)
    synchronized SseEmitter stream() {
        var emitter = new SseEmitter(60_000L);
        emitter.onCompletion(() -> listeners.remove(emitter));
        emitter.onTimeout(emitter::complete);
        emitter.onError(e -> listeners.remove(emitter));
        listeners.add(emitter);
        send(emitter);
        return emitter;
    }

    private void send(SseEmitter emitter) {
        try {
            emitter.send(job);
            if (!Set.of("running","cancelling").contains(job.state())) {
                listeners.remove(emitter);
                emitter.complete();
            }
        } catch (IOException | IllegalStateException e) {
            listeners.remove(emitter);
        }
    }

    private void announce(Job next) {
        job = next;
        listeners.forEach(this::send);
    }

    private boolean forbidden(HttpServletRequest request) throws IOException {
        String host = request.getHeader("Host");
        return !InetAddress.getByName(request.getRemoteAddr()).isLoopbackAddress() || host == null
                || !host.matches("(127\\.0\\.0\\.1|localhost)(:[0-9]{1,5})?")
                || !("http://" + host).equals(request.getHeader("Origin"))
                || !"1".equals(request.getHeader("X-Valuation-Update"));
    }

    @PostMapping("/cancel")
    synchronized ResponseEntity<Job> cancel(@RequestParam long startedAt, HttpServletRequest request) throws IOException {
        if (forbidden(request)) return ResponseEntity.status(HttpStatus.FORBIDDEN).build();
        Job current = job;
        if (!current.state().equals("running") || startedAt != current.startedAt() || current.percent() >= 96)
            return ResponseEntity.status(HttpStatus.CONFLICT).body(current);
        // The publisher claims the same path exclusively before replacing its first file.
        try {
            Files.createFile(decision);
        } catch (FileAlreadyExistsException e) {
            return ResponseEntity.status(HttpStatus.CONFLICT).body(current);
        }
        announce(new Job(current.kind(), "cancelling", current.percent(), "正在终止采集并清理临时文件", startedAt));
        return ResponseEntity.accepted().body(job);
    }

    @PostMapping("/{kind}")
    synchronized ResponseEntity<Job> start(@PathVariable String kind,
            @RequestParam(defaultValue = "false") boolean force, HttpServletRequest request) throws IOException {
        if (!Set.of("market","reports").contains(kind)) return ResponseEntity.notFound().build();
        if (forbidden(request)) return ResponseEntity.status(HttpStatus.FORBIDDEN).build();
        if (Set.of("running","cancelling").contains(job.state())) return ResponseEntity.status(HttpStatus.CONFLICT).body(job);
        decision = Files.createDirectories(root.resolve("网页/.cache")).resolve("update-" + UUID.randomUUID());
        job = new Job(kind, "running", 0, "正在启动采集程序", Math.max(Instant.now().toEpochMilli(),job.startedAt()+1));
        Job accepted = job;
        CompletableFuture.runAsync(() -> execute(accepted, force));
        return ResponseEntity.accepted().body(accepted);
    }

    Process launch(String kind, boolean force) throws IOException {
        var builder = new ProcessBuilder(python, "-X", "utf8", "-u", "-B", "采集/代码/dashboard_update.py", kind)
                .directory(root.toFile()).redirectErrorStream(true);
        builder.environment().put("VALUATION_DECISION", decision.toString());
        builder.environment().put("VALUATION_FORCE",force ? "1" : "0");
        return builder.start();
    }

    private synchronized void progress(int percent, String text) {
        if (job.state().equals("running"))
            announce(new Job(job.kind(), "running", Math.max(job.percent(),percent), text, job.startedAt()));
    }

    private synchronized void finish(String state, String text) {
        try { Files.deleteIfExists(decision); } catch (IOException ignored) { /* unique per task */ }
        if ("cancelling".equals(job.state())) {
            state = "cancelled";
            text = "已终止本次更新，保留原有文件。再次更新会重新检查本地数据。";
        }
        announce(new Job(job.kind(),state,state.equals("success") ? 100 : job.percent(),text,job.startedAt()));
    }

    private void execute(Job current, boolean force) {
        String kind = current.kind();
        String outcome = null;
        String failure = "任务未完成，请查看 网页/.cache/update.log";
        try {
            Path log = root.resolve("网页/.cache/update.log");
            Files.createDirectories(log.getParent());
            Process process;
            try (PrintWriter writer = new PrintWriter(Files.newBufferedWriter(log, StandardCharsets.UTF_8),true)) {
                process = launch(kind, force);
                try (var reader = process.inputReader(StandardCharsets.UTF_8)) {
                    String line;
                    while ((line = reader.readLine()) != null) {
                        writer.println(line);
                        if (!line.startsWith("@@")) continue;
                        int sep = line.indexOf('|');
                        if (sep < 3) continue;
                        int percent;
                        try {
                            percent = Integer.parseInt(line.substring(2,sep));
                        } catch (NumberFormatException ignored) { continue; }
                        String text = line.substring(sep + 1);
                        if (percent < 0) failure = text;
                        else if (percent == 100) outcome = text;
                        else if (percent < 100) progress(percent,text);
                    }
                } finally {
                    process.waitFor();
                }
            }
            if (process.exitValue() == 0 && outcome != null) {
                finish("success",outcome);
                return;
            }
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            failure = "服务中断，请检查任务日志。";
        } catch (IOException e) {
            failure = "无法运行采集程序，请检查 Python 环境和日志目录权限。";
        }
        finish("failed",failure);
    }
}
