package notify

import (
	"context"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"sort"
	"strconv"
	"time"
)

const (
	maxPrometheusResponseBytes = 2 << 20
	memoryMonitorQuery         = `100 * max by (namespace, pod, container) (container_memory_working_set_bytes{container!="",container!="POD"}) / max by (namespace, pod, container) (container_spec_memory_limit_bytes{container!="",container!="POD"} > 0 and container_spec_memory_limit_bytes{container!="",container!="POD"} < 1e18)`
	memoryUsageBytesQuery      = `max by (namespace, pod, container) (container_memory_working_set_bytes{container!="",container!="POD"})`
	memoryLimitBytesQuery      = `max by (namespace, pod, container) (container_spec_memory_limit_bytes{container!="",container!="POD"} > 0 and container_spec_memory_limit_bytes{container!="",container!="POD"} < 1e18)`
)

type promVectorResponse struct {
	Status string `json:"status"`
	Data   struct {
		Result []struct {
			Metric map[string]string `json:"metric"`
			Value  [2]any            `json:"value"`
		} `json:"result"`
	} `json:"data"`
}

// RunMemoryMonitorLoop periodically queries Prometheus and alerts Telegram/Email when any container exceeds the RAM threshold.
// It exits quietly when PrometheusURL is empty.
func (s *Service) RunMemoryMonitorLoop(ctx context.Context, interval time.Duration) {
	if s.opts.PrometheusURL == "" {
		return
	}
	if interval <= 0 {
		interval = 2 * time.Minute
	}
	ticker := time.NewTicker(interval)
	defer ticker.Stop()
	for {
		select {
		case <-ctx.Done():
			return
		case <-ticker.C:
			s.checkMemoryOnce(ctx)
		}
	}
}

// checkMemoryOnce queries container RAM ratios, applies per-container cooldown and dispatches one grouped alert.
func (s *Service) checkMemoryOnce(parentCtx context.Context) {
	ctx, cancel := context.WithTimeout(parentCtx, s.opts.SendTimeout)
	defer cancel()

	settings, err := s.store.GetSettings(ctx)
	if err != nil || !settings.OnHighMemory || !s.hasActiveChannel(settings) {
		return
	}
	alerts, err := queryHighMemoryAlerts(ctx, s.httpClient(), s.opts.PrometheusURL, s.opts.MemoryAlertThresholdPercent)
	if err != nil {
		s.logger.WarnContext(ctx, "failed to query prometheus memory metrics", "error", err)
		return
	}
	now := s.opts.Now()
	cooldown := s.opts.MemoryAlertCooldown
	if cooldown <= 0 {
		cooldown = 30 * time.Minute
	}
	due := make([]MemoryAlert, 0, len(alerts))
	for _, a := range alerts {
		key := "mem:" + a.Namespace + "/" + a.Pod + "/" + a.Container
		if s.allowAlertWithCooldown(key, now, cooldown) {
			due = append(due, a)
		}
	}
	if len(due) == 0 {
		return
	}
	msg := FormatMemoryAlertMessage(due, s.opts.MemoryAlertThresholdPercent, s.opts.PublicURL, now)
	report := s.dispatch(ctx, settings, msg, false)
	if anySent(report) {
		for _, a := range due {
			s.recordAlertSent("mem:"+a.Namespace+"/"+a.Pod+"/"+a.Container, now)
		}
	}
}

func (s *Service) httpClient() *http.Client {
	if s.opts.HTTPClient != nil {
		return s.opts.HTTPClient
	}
	return &http.Client{Timeout: 10 * time.Second}
}

func queryHighMemoryAlerts(ctx context.Context, client *http.Client, baseURL string, thresholdPct int) ([]MemoryAlert, error) {
	if thresholdPct <= 0 || thresholdPct > 100 {
		thresholdPct = 85
	}
	pctSamples, err := queryPromVector(ctx, client, baseURL, memoryMonitorQuery)
	if err != nil {
		return nil, err
	}
	usedSamples, err := queryPromVector(ctx, client, baseURL, memoryUsageBytesQuery)
	if err != nil {
		usedSamples = nil
	}
	limitSamples, err := queryPromVector(ctx, client, baseURL, memoryLimitBytesQuery)
	if err != nil {
		limitSamples = nil
	}

	alerts := make([]MemoryAlert, 0)
	for key, pct := range pctSamples {
		if pct < float64(thresholdPct) {
			continue
		}
		ns, pod, container := splitPromKey(key)
		alert := MemoryAlert{
			Namespace: ns,
			Pod:       pod,
			Container: container,
			Percent:   pct,
		}
		if used, ok := usedSamples[key]; ok {
			alert.UsedMB = int64(used / (1024 * 1024))
		}
		if limit, ok := limitSamples[key]; ok {
			alert.LimitMB = int64(limit / (1024 * 1024))
		}
		alerts = append(alerts, alert)
	}
	sort.Slice(alerts, func(i, j int) bool {
		if alerts[i].Percent != alerts[j].Percent {
			return alerts[i].Percent > alerts[j].Percent
		}
		return alerts[i].Namespace+"/"+alerts[i].Pod+"/"+alerts[i].Container < alerts[j].Namespace+"/"+alerts[j].Pod+"/"+alerts[j].Container
	})
	return alerts, nil
}

func queryPromVector(ctx context.Context, client *http.Client, baseURL, promQL string) (map[string]float64, error) {
	endpoint := baseURL + "/api/v1/query?query=" + url.QueryEscape(promQL)
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, endpoint, nil)
	if err != nil {
		return nil, fmt.Errorf("build prometheus request: %w", err)
	}
	resp, err := client.Do(req)
	if err != nil {
		return nil, fmt.Errorf("send prometheus query: %w", err)
	}
	defer resp.Body.Close()
	data, err := io.ReadAll(io.LimitReader(resp.Body, maxPrometheusResponseBytes+1))
	if err != nil || len(data) > maxPrometheusResponseBytes {
		return nil, fmt.Errorf("read prometheus response: exceeded limit or io error")
	}
	if resp.StatusCode != http.StatusOK {
		return nil, fmt.Errorf("prometheus query returned status %d", resp.StatusCode)
	}
	var parsed promVectorResponse
	if err := json.Unmarshal(data, &parsed); err != nil {
		return nil, fmt.Errorf("decode prometheus response: %w", err)
	}
	if parsed.Status != "success" {
		return nil, fmt.Errorf("prometheus query status %q", parsed.Status)
	}
	out := make(map[string]float64, len(parsed.Data.Result))
	for _, sample := range parsed.Data.Result {
		raw, ok := sample.Value[1].(string)
		if !ok {
			continue
		}
		val, err := strconv.ParseFloat(raw, 64)
		if err != nil {
			continue
		}
		key := sample.Metric["namespace"] + "\x00" + sample.Metric["pod"] + "\x00" + sample.Metric["container"]
		out[key] = val
	}
	return out, nil
}

func splitPromKey(key string) (namespace, pod, container string) {
	parts := [3]string{}
	start, idx := 0, 0
	for i := 0; i < len(key) && idx < 2; i++ {
		if key[i] == 0 {
			parts[idx] = key[start:i]
			idx++
			start = i + 1
		}
	}
	parts[idx] = key[start:]
	return parts[0], parts[1], parts[2]
}
