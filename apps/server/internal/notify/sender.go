package notify

import (
	"bytes"
	"context"
	"crypto/tls"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"mime"
	"net"
	"net/http"
	"net/smtp"
	"strconv"
	"strings"
	"time"

	"github.com/giakiet05/thesis/apps/server/internal/config"
)

const (
	defaultTelegramBaseURL = "https://api.telegram.org"
	telegramMaxMessageLen  = 4000
	defaultMaxRetries      = 2
	defaultRetryBackoff    = 500 * time.Millisecond
)

// permanentError marks a delivery error that should not be retried (for example HTTP 400/401/403).
type permanentError struct {
	err error
}

// Error returns the wrapped error text.
func (e permanentError) Error() string { return e.err.Error() }

// Unwrap exposes the underlying error for errors.Is / errors.As.
func (e permanentError) Unwrap() error { return e.err }

// RetryOptions controls bounded delivery retries.
type RetryOptions struct {
	MaxRetries int
	BaseDelay  time.Duration
}

// withRetry runs fn up to MaxRetries+1 times while respecting ctx cancellation and skipping permanent errors.
func withRetry(ctx context.Context, opts RetryOptions, fn func(context.Context) error) error {
	attempts := opts.MaxRetries + 1
	if attempts < 1 {
		attempts = 1
	}
	delay := opts.BaseDelay
	if delay <= 0 {
		delay = defaultRetryBackoff
	}
	var lastErr error
	for attempt := 0; attempt < attempts; attempt++ {
		if ctx.Err() != nil {
			return ctx.Err()
		}
		err := fn(ctx)
		if err == nil {
			return nil
		}
		lastErr = err
		var perm permanentError
		if errors.As(err, &perm) || attempt == attempts-1 {
			return err
		}
		timer := time.NewTimer(delay * time.Duration(attempt+1))
		select {
		case <-ctx.Done():
			timer.Stop()
			return ctx.Err()
		case <-timer.C:
		}
	}
	return lastErr
}

// EmailNotifier delivers plain-text UTF-8 messages over SMTP using the Go standard library.
type EmailNotifier struct {
	host       string
	port       int
	username   string
	password   string
	from       string
	timeout    time.Duration
	retry      RetryOptions
	dialDirect func(ctx context.Context, addr string, from string, recipients []string, raw []byte) error
}

// NewEmailNotifier builds an SMTP notifier from environment-sourced configuration.
func NewEmailNotifier(cfg config.NotifyConfig) *EmailNotifier {
	timeout := cfg.RequestTimeout
	if timeout <= 0 {
		timeout = 10 * time.Second
	}
	n := &EmailNotifier{
		host:     cfg.SMTPHost,
		port:     cfg.SMTPPort,
		username: cfg.SMTPUser,
		password: cfg.SMTPPassword,
		from:     cfg.SMTPFrom,
		timeout:  timeout,
		retry:    RetryOptions{MaxRetries: defaultMaxRetries, BaseDelay: defaultRetryBackoff},
	}
	n.dialDirect = n.sendSMTP
	return n
}

// Channel returns ChannelEmail.
func (n *EmailNotifier) Channel() Channel { return ChannelEmail }

// Configured reports whether SMTP host and sender address are configured.
func (n *EmailNotifier) Configured() bool {
	return n != nil && n.host != "" && n.from != ""
}

// Send formats an RFC 5322 UTF-8 message and delivers it to all recipients with bounded retries.
func (n *EmailNotifier) Send(ctx context.Context, recipients []string, msg Message) error {
	if !n.Configured() {
		return permanentError{err: errors.New("SMTP is not configured")}
	}
	if len(recipients) == 0 {
		return permanentError{err: errors.New("no email recipients configured")}
	}
	raw := buildEmailPayload(n.from, recipients, msg)
	addr := net.JoinHostPort(n.host, strconv.Itoa(n.port))
	return withRetry(ctx, n.retry, func(attemptCtx context.Context) error {
		return n.dialDirect(attemptCtx, addr, n.from, recipients, raw)
	})
}

// buildEmailPayload builds an RFC 5322 plain-text UTF-8 message with MIME-encoded subject header.
func buildEmailPayload(from string, recipients []string, msg Message) []byte {
	subject := strings.ReplaceAll(strings.ReplaceAll(msg.Subject, "\r", " "), "\n", " ")
	encodedSubject := mime.BEncoding.Encode("utf-8", subject)
	body := strings.ReplaceAll(msg.Body, "\r\n", "\n")
	body = strings.ReplaceAll(body, "\n", "\r\n")
	var buf bytes.Buffer
	buf.WriteString("From: " + from + "\r\n")
	buf.WriteString("To: " + strings.Join(recipients, ", ") + "\r\n")
	buf.WriteString("Subject: " + encodedSubject + "\r\n")
	buf.WriteString("MIME-Version: 1.0\r\n")
	buf.WriteString("Content-Type: text/plain; charset=\"UTF-8\"\r\n")
	buf.WriteString("Content-Transfer-Encoding: 8bit\r\n")
	buf.WriteString("\r\n")
	buf.WriteString(body)
	if !strings.HasSuffix(body, "\r\n") {
		buf.WriteString("\r\n")
	}
	return buf.Bytes()
}

// sendSMTP connects over implicit TLS (port 465) or plain + STARTTLS and sends the message.
func (n *EmailNotifier) sendSMTP(ctx context.Context, addr string, from string, recipients []string, raw []byte) error {
	dialCtx, cancel := context.WithTimeout(ctx, n.timeout)
	defer cancel()
	dialer := &net.Dialer{Timeout: n.timeout}
	tlsConfig := &tls.Config{ServerName: n.host, MinVersion: tls.VersionTLS12}

	var conn net.Conn
	var err error
	if n.port == 465 {
		tlsDialer := &tls.Dialer{NetDialer: dialer, Config: tlsConfig}
		conn, err = tlsDialer.DialContext(dialCtx, "tcp", addr)
	} else {
		conn, err = dialer.DialContext(dialCtx, "tcp", addr)
	}
	if err != nil {
		return fmt.Errorf("dial SMTP %s: %w", addr, err)
	}
	if deadline, ok := dialCtx.Deadline(); ok {
		_ = conn.SetDeadline(deadline)
	}
	client, err := smtp.NewClient(conn, n.host)
	if err != nil {
		_ = conn.Close()
		return fmt.Errorf("init SMTP client: %w", err)
	}
	defer func() { _ = client.Close() }()

	if n.port != 465 {
		if ok, _ := client.Extension("STARTTLS"); ok {
			if err := client.StartTLS(tlsConfig); err != nil {
				return fmt.Errorf("SMTP STARTTLS: %w", err)
			}
		}
	}
	if n.username != "" {
		auth := smtp.PlainAuth("", n.username, n.password, n.host)
		if err := client.Auth(auth); err != nil {
			return permanentError{err: fmt.Errorf("SMTP auth failed: %w", err)}
		}
	}
	if err := client.Mail(from); err != nil {
		return fmt.Errorf("SMTP MAIL FROM: %w", err)
	}
	for _, rcpt := range recipients {
		if err := client.Rcpt(rcpt); err != nil {
			return fmt.Errorf("SMTP RCPT TO %s: %w", rcpt, err)
		}
	}
	writer, err := client.Data()
	if err != nil {
		return fmt.Errorf("SMTP DATA: %w", err)
	}
	if _, err := writer.Write(raw); err != nil {
		_ = writer.Close()
		return fmt.Errorf("SMTP write body: %w", err)
	}
	if err := writer.Close(); err != nil {
		return fmt.Errorf("SMTP finish DATA: %w", err)
	}
	if err := client.Quit(); err != nil {
		return fmt.Errorf("SMTP QUIT: %w", err)
	}
	return nil
}

// TelegramNotifier delivers plain-text messages via the Telegram Bot API `sendMessage` endpoint.
type TelegramNotifier struct {
	token   string
	baseURL string
	client  *http.Client
	retry   RetryOptions
}

// NewTelegramNotifier builds a Telegram Bot API notifier with an optional custom base URL (for tests).
func NewTelegramNotifier(cfg config.NotifyConfig, baseURL string, httpClient *http.Client) *TelegramNotifier {
	timeout := cfg.RequestTimeout
	if timeout <= 0 {
		timeout = 10 * time.Second
	}
	if strings.TrimSpace(baseURL) == "" {
		baseURL = defaultTelegramBaseURL
	}
	if httpClient == nil {
		httpClient = &http.Client{Timeout: timeout}
	}
	return &TelegramNotifier{
		token:   cfg.TelegramBotToken,
		baseURL: strings.TrimRight(baseURL, "/"),
		client:  httpClient,
		retry:   RetryOptions{MaxRetries: defaultMaxRetries, BaseDelay: defaultRetryBackoff},
	}
}

// Channel returns ChannelTelegram.
func (n *TelegramNotifier) Channel() Channel { return ChannelTelegram }

// Configured reports whether TELEGRAM_BOT_TOKEN is set.
func (n *TelegramNotifier) Configured() bool {
	return n != nil && n.token != ""
}

// Send delivers the formatted message to every chat ID, splitting long bodies under Telegram's 4096-rune limit.
func (n *TelegramNotifier) Send(ctx context.Context, chatIDs []string, msg Message) error {
	if !n.Configured() {
		return permanentError{err: errors.New("Telegram bot token is not configured")}
	}
	if len(chatIDs) == 0 {
		return permanentError{err: errors.New("no Telegram chat IDs configured")}
	}
	text := strings.TrimSpace(msg.Subject)
	if body := strings.TrimSpace(msg.Body); body != "" {
		if text != "" {
			text += "\n\n" + body
		} else {
			text = body
		}
	}
	chunks := splitTelegramText(text, telegramMaxMessageLen)
	var errs []error
	for _, chatID := range chatIDs {
		for _, chunk := range chunks {
			err := withRetry(ctx, n.retry, func(attemptCtx context.Context) error {
				return n.sendChunk(attemptCtx, chatID, chunk)
			})
			if err != nil {
				errs = append(errs, fmt.Errorf("chat %s: %w", chatID, err))
				break
			}
		}
	}
	return errors.Join(errs...)
}

// sendChunk calls POST /bot<token>/sendMessage once.
func (n *TelegramNotifier) sendChunk(ctx context.Context, chatID, text string) error {
	payload := struct {
		ChatID                string `json:"chat_id"`
		Text                  string `json:"text"`
		DisableWebPagePreview bool   `json:"disable_web_page_preview"`
	}{
		ChatID:                chatID,
		Text:                  text,
		DisableWebPagePreview: true,
	}
	bodyBytes, err := json.Marshal(payload)
	if err != nil {
		return permanentError{err: fmt.Errorf("marshal Telegram payload: %w", err)}
	}
	endpoint := fmt.Sprintf("%s/bot%s/sendMessage", n.baseURL, n.token)
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, endpoint, bytes.NewReader(bodyBytes))
	if err != nil {
		return permanentError{err: fmt.Errorf("build Telegram request: %w", err)}
	}
	req.Header.Set("Content-Type", "application/json")
	resp, err := n.client.Do(req)
	if err != nil {
		// Never expose the bot token embedded in the request URL.
		return fmt.Errorf("Telegram API request failed: %s", sanitizeToken(err.Error(), n.token))
	}
	defer func() { _ = resp.Body.Close() }()
	rawResp, _ := io.ReadAll(io.LimitReader(resp.Body, 4096))
	if resp.StatusCode >= 200 && resp.StatusCode < 300 {
		var parsed struct {
			OK          bool   `json:"ok"`
			Description string `json:"description"`
		}
		if err := json.Unmarshal(rawResp, &parsed); err == nil && !parsed.OK {
			return permanentError{err: fmt.Errorf("Telegram rejected message: %s", parsed.Description)}
		}
		return nil
	}
	var errResp struct {
		Description string `json:"description"`
	}
	desc := strings.TrimSpace(string(rawResp))
	if err := json.Unmarshal(rawResp, &errResp); err == nil && errResp.Description != "" {
		desc = errResp.Description
	}
	apiErr := fmt.Errorf("Telegram HTTP %d: %s", resp.StatusCode, sanitizeToken(desc, n.token))
	if resp.StatusCode >= 400 && resp.StatusCode < 500 && resp.StatusCode != http.StatusTooManyRequests {
		return permanentError{err: apiErr}
	}
	return apiErr
}

// splitTelegramText splits text on newline boundaries so each chunk fits within maxRunes.
func splitTelegramText(text string, maxRunes int) []string {
	if maxRunes <= 0 {
		maxRunes = telegramMaxMessageLen
	}
	runes := []rune(text)
	if len(runes) <= maxRunes {
		return []string{text}
	}
	chunks := make([]string, 0, len(runes)/maxRunes+1)
	remaining := text
	for len([]rune(remaining)) > maxRunes {
		part := string([]rune(remaining)[:maxRunes])
		cut := strings.LastIndex(part, "\n")
		if cut < maxRunes/2 {
			cut = len(part)
		}
		chunks = append(chunks, strings.TrimSpace(remaining[:cut]))
		remaining = strings.TrimSpace(remaining[cut:])
	}
	if remaining != "" {
		chunks = append(chunks, remaining)
	}
	return chunks
}

// sanitizeToken strips the bot token from error text so secrets never enter logs or MongoDB.
func sanitizeToken(text, token string) string {
	if token == "" {
		return text
	}
	return strings.ReplaceAll(text, token, "[REDACTED]")
}
