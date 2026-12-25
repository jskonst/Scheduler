package main

import (
	"context"
	"errors"
	"log/slog"
	"net"
	"net/http"
	"os"
	"os/signal"
	"strconv"
	"strings"
	"syscall"
	"time"

	"github.com/J0es1ick/Scheduler/internal/assistant"
	"github.com/J0es1ick/Scheduler/internal/buildinfo"
	"github.com/J0es1ick/Scheduler/internal/config"
	"github.com/J0es1ick/Scheduler/internal/database"
	"github.com/J0es1ick/Scheduler/internal/logging"
	"github.com/J0es1ick/Scheduler/internal/messenger"
	"github.com/J0es1ick/Scheduler/internal/miniapp"
	"github.com/J0es1ick/Scheduler/internal/repository"
	operationsrepo "github.com/J0es1ick/Scheduler/internal/repository/operations"
	supportrepo "github.com/J0es1ick/Scheduler/internal/repository/support"
	"github.com/J0es1ick/Scheduler/internal/service"
	catalogservice "github.com/J0es1ick/Scheduler/internal/service/catalog"
	metricsservice "github.com/J0es1ick/Scheduler/internal/service/metrics"
	profileservice "github.com/J0es1ick/Scheduler/internal/service/profiles"
	supportservice "github.com/J0es1ick/Scheduler/internal/service/support"
	botpkg "github.com/J0es1ick/Scheduler/internal/telegram-bot"
	"github.com/J0es1ick/Scheduler/internal/telegram-bot/handlers"
	"github.com/J0es1ick/Scheduler/internal/telegram-bot/state"
	"github.com/J0es1ick/Scheduler/internal/telegramlimit"
	"github.com/J0es1ick/Scheduler/internal/worker"
	_ "github.com/jackc/pgx/v5/stdlib"
	tgbotapi "gopkg.in/telebot.v3"
)

func main() {
	slog.SetDefault(slog.New(slog.NewJSONHandler(os.Stdout, &slog.HandlerOptions{
		Level: slog.LevelInfo,
	})))

	slog.Info("starting scheduler bot", "build", buildinfo.Values())

	cfg, err := config.InitConfig()
	if err != nil {
		slog.Error("config init failed", "err", err)
		os.Exit(1)
	}
	slog.SetDefault(logging.NewJSONLogger(
		os.Stdout,
		slog.LevelInfo,
		cfg.BotToken,
		cfg.Database.Password,
		cfg.Admin.AccessToken,
		cfg.Admin.MetricsToken,
	))
	ctx, cancel := signal.NotifyContext(context.Background(), syscall.SIGINT, syscall.SIGTERM)
	defer cancel()

	db, err := database.NewDatabase(cfg)
	if err != nil {
		slog.Error("database connect failed", "err", err)
		os.Exit(1)
	}
	verifyCtx, verifyCancel := context.WithTimeout(context.Background(), 30*time.Second)
	if err := database.VerifyMigrations(verifyCtx, db.DB); err != nil {
		verifyCancel()
		slog.Error("database schema verification failed", "err", err)
		os.Exit(1)
	}
	verifyCancel()
	defer func() {
		if err := db.Close(); err != nil {
			slog.Error("db close failed", "err", err)
		}
	}()

	telegramLimiter := telegramlimit.New(
		telegramlimit.DefaultGlobalInterval,
		telegramlimit.DefaultRecipientInterval,
	)
	userRepo := repository.NewUserRepository(db.DB)
	stateManager := state.NewManagerWithTTL(time.Duration(cfg.BotStateTTLMinutes) * time.Minute)
	telegramHTTPClient := newTelegramHTTPClient(telegramLimiter)
	bot, err := tgbotapi.NewBot(tgbotapi.Settings{
		URL:     cfg.BotTelegramAPIURL,
		Token:   cfg.BotToken,
		OnError: telegramErrorHandler(telegramLimiter, botpkg.EnforceUserRestrictions(ctx, userRepo, stateManager)),
		Client:  telegramHTTPClient,
	})
	if err != nil {
		slog.Error("telegram bot init failed", "err", err)
		os.Exit(1)
	}
	botUsername, err := botpkg.ConfigureIdentity(bot, cfg.BotUsername, cfg.BotPublicURL)
	if err != nil {
		slog.Error("telegram bot identity configuration failed", "err", err)
		os.Exit(1)
	}
	slog.Info("telegram bot identity configured", "username", botUsername)

	// --- Репозитории ---
	lessonRepo := repository.NewLessonRepository(db.DB)
	semesterRepo := repository.NewSemesterRepository(db.DB)
	groupRepo := repository.NewGroupRepository(db.DB)
	universityRepo := repository.NewUniversityRepository(db.DB)
	subscriptionRepo := repository.NewSubscriptionRepository(db.DB)
	supportRequestRepo := supportrepo.NewSupportRequestRepository(db.DB)
	metricsRepo := operationsrepo.NewMetricsRepository(db.DB)
	chatProfileRepo := repository.NewChatProfileRepository(db.DB)
	reminderRepo := repository.NewReminderRepository(db.DB)
	workerStatusRepo := operationsrepo.NewWorkerStatusRepository(db.DB)
	notificationRepo := repository.NewNotificationRepository(db.DB)

	// --- Сервисы ---
	scheduleService := service.NewScheduleService(lessonRepo, semesterRepo, groupRepo)
	userService := profileservice.NewUserService(userRepo)
	subscriptionService := service.NewSubscriptionService(subscriptionRepo)
	supportRequestService := supportservice.NewSupportRequestService(supportRequestRepo)
	metricsService := metricsservice.NewMetricsService(metricsRepo)
	chatProfileService := profileservice.NewChatProfileService(chatProfileRepo)
	groupService := catalogservice.NewGroupService(groupRepo)
	universityService := catalogservice.NewUniversityService(universityRepo)
	scope := messenger.Scope{DB: db.DB, Channel: messenger.Telegram}
	universityService.Scope = scope
	groupService.Scope = scope
	scheduleService.Scope = scope
	// --- Telegram ---
	stateCleanupDone := stateManager.StartCleanup(ctx, time.Minute)
	handler := handlers.NewHandler(
		scheduleService, userService, groupService,
		universityService, stateManager, subscriptionService, supportRequestService,
		metricsService, chatProfileService, telegramLimiter, cfg.Admin.PublicURL, cfg.ProjectURL,
	)
	if cfg.AssistantPort != 0 {
		handler.Assistant = assistant.NewClient(uint16(cfg.AssistantPort))
	}
	handler.AI = &assistant.Engine{DB: db.DB, Parser: handler.Assistant, PublicURL: cfg.Admin.PublicURL}
	handlerTracker := botpkg.NewHandlerTracker()
	bot.Use(
		botpkg.RecoverPanics(),
		requireTelegram(ctx, scope),
		botpkg.EnforceUserRestrictions(ctx, userRepo, stateManager),
		handlerTracker.Middleware(),
		botpkg.SerializeBySender(cfg.BotMaxPendingPerSender),
		botpkg.LimitConcurrent(cfg.BotMaxConcurrentHandlers),
		botpkg.EnforceUserRestrictions(ctx, userRepo, stateManager),
		botpkg.CommandStatePolicy(stateManager),
		botpkg.LimitOutboundByRecipient(ctx, telegramLimiter, userRepo),
	)
	commandsReady := botpkg.Register(ctx, bot, handler)

	workerMonitor := worker.NewMonitor()
	workerMonitor.Register(worker.DailyWorkerName, 2*time.Minute)
	workerMonitor.Register(worker.ReminderWorkerName, 2*time.Minute)
	workerMonitor.Register(worker.NotificationWorkerName, 2*time.Minute)
	health := botpkg.NewHealth(db.DB, workerMonitor)
	healthListener, err := net.Listen("tcp", ":"+cfg.BotHealthPort)
	if err != nil {
		slog.Error("bot health listener failed", "port", cfg.BotHealthPort, "err", err)
		os.Exit(1)
	}
	healthServer := &http.Server{
		Handler:           health.Handler(),
		ReadHeaderTimeout: 5 * time.Second,
		IdleTimeout:       30 * time.Second,
	}
	healthErrors := make(chan error, 1)
	go func() {
		slog.Info("bot health server started", "port", cfg.BotHealthPort)
		if serveErr := healthServer.Serve(healthListener); serveErr != nil && !errors.Is(serveErr, http.ErrServerClosed) {
			healthErrors <- serveErr
		}
	}()
	go func() {
		select {
		case <-commandsReady:
			health.SetCommandsConfigured(true)
		case <-ctx.Done():
		}
	}()

	dailyDone := worker.NewDailyWorker(repository.NewDailyRepository(db.DB), workerStatusRepo).Start(ctx, workerMonitor)
	reminderWorker := worker.NewReminderWorker(
		reminderRepo,
		workerStatusRepo,
		scheduleService,
		30*time.Second,
	)
	reminderDone := reminderWorker.Start(ctx, workerMonitor)
	notificationWorker := worker.NewNotificationWorker(notificationRepo, bot,
		time.Duration(cfg.NotificationPollSeconds)*time.Second,
		worker.NotificationOptions{
			DailySchedule:   handler.PrepareDailySchedule,
			DescribeChanges: scheduleService.DescribeNotifications,
			Schedule:        scheduleService,
			BatchSize:       cfg.NotificationBatchSize,
			MaxBatches:      cfg.NotificationMaxBatches,
			Limiter:         telegramLimiter,
		})
	notificationDone := notificationWorker.Start(ctx, workerMonitor)
	go keepAdminMenusConfigured(ctx, bot, userRepo, cfg.Admin.PublicURL, telegramLimiter, scope)

	// --- Бот ---
	health.SetPolling(true)
	go func() {
		slog.Info("bot started")
		bot.Start()
		health.SetPolling(false)
		if ctx.Err() == nil {
			slog.Error("Telegram polling stopped unexpectedly")
			cancel()
		}
	}()

	select {
	case <-ctx.Done():
	case healthErr := <-healthErrors:
		slog.Error("bot health server stopped unexpectedly", "err", healthErr)
		cancel()
	}
	slog.Info("shutdown signal received, stopping...")
	health.SetPolling(false)
	handlerTracker.StopAccepting()
	bot.Stop()
	shutdownCtx, shutdownCancel := context.WithTimeout(context.Background(), 30*time.Second)
	defer shutdownCancel()
	if err := handlerTracker.Wait(shutdownCtx); err != nil {
		slog.Warn("Telegram handlers did not stop before deadline", "err", err)
	}
	if err := waitForBackgroundTasks(shutdownCtx, reminderDone, notificationDone, dailyDone, stateCleanupDone); err != nil {
		slog.Warn("background tasks did not stop before deadline", "err", err)
	}
	if err := healthServer.Shutdown(shutdownCtx); err != nil {
		slog.Error("bot health server shutdown failed", "err", err)
	}
	slog.Info("bot stopped")
}

func newTelegramHTTPClient(limiter *telegramlimit.Limiter) *http.Client {
	return &http.Client{
		Timeout:   25 * time.Second,
		Transport: telegramlimit.NewTransport(http.DefaultTransport, limiter),
	}
}

func waitForBackgroundTasks(ctx context.Context, tasks ...<-chan struct{}) error {
	for _, done := range tasks {
		if done == nil {
			continue
		}
		select {
		case <-done:
		case <-ctx.Done():
			return ctx.Err()
		}
	}
	return nil
}

func keepAdminMenusConfigured(
	ctx context.Context,
	bot *tgbotapi.Bot,
	users *repository.UserRepository,
	publicURL string,
	limiter *telegramlimit.Limiter,
	scope messenger.Scope,
) {
	const syncInterval = 30 * time.Second
	if _, err := miniapp.EditorURL(publicURL); err != nil {
		slog.Warn("Mini App menu is disabled until ADMIN_PUBLIC_URL is a public HTTPS URL")
		return
	}
	firstSync := true
	for {
		enabled, err := scope.Enabled(ctx)
		if err != nil {
			slog.Warn("Telegram menu settings unavailable")
		} else if enabled && configureAdminMenus(ctx, bot, users, publicURL, limiter) {
			if firstSync {
				slog.Info("Mini App menu configured for administrators")
				firstSync = false
			}
		} else if enabled {
			slog.Warn("Telegram API is unavailable; Mini App menu configuration will be retried")
		}
		select {
		case <-ctx.Done():
			return
		case <-time.After(syncInterval):
		}
	}
}

func configureAdminMenus(
	parent context.Context,
	bot *tgbotapi.Bot,
	users *repository.UserRepository,
	publicURL string,
	limiter *telegramlimit.Limiter,
) bool {
	const pageSize = 200
	regularFingerprint := miniapp.MenuFingerprint(publicURL, false)
	adminFingerprint := miniapp.MenuFingerprint(publicURL, true)
	afterID := ""
	for {
		pageCtx, cancel := context.WithTimeout(parent, 5*time.Second)
		items, err := users.GetUsersPendingMenuSync(
			pageCtx, afterID, pageSize, adminFingerprint, regularFingerprint,
		)
		cancel()
		if err != nil {
			slog.Warn("load users page for Mini App menu failed", "after_user_id", afterID, "err", err)
			return false
		}
		for _, user := range items {
			telegramID, parseErr := strconv.ParseInt(user.ID, 10, 64)
			if parseErr != nil {
				continue
			}
			if err = limiter.Wait(parent, user.ID); err != nil {
				return false
			}
			configureErr := miniapp.ConfigureMenu(
				bot,
				&tgbotapi.User{ID: telegramID},
				publicURL,
				user.IsAdmin,
			)
			if _, limited := limiter.Observe(configureErr); limited {
				if err = limiter.Wait(parent, user.ID); err != nil {
					return false
				}
				configureErr = miniapp.ConfigureMenu(
					bot,
					&tgbotapi.User{ID: telegramID},
					publicURL,
					user.IsAdmin,
				)
				limiter.Observe(configureErr)
			}
			if configureErr != nil {
				if !permanentTelegramMenuError(configureErr) {
					slog.Warn("Mini App menu configuration temporarily failed", "user_id", user.ID, "err", configureErr)
					return false
				}
				slog.Debug("Mini App menu cannot be configured for user", "user_id", user.ID, "err", configureErr)
			}
			fingerprint := regularFingerprint
			if user.IsAdmin {
				fingerprint = adminFingerprint
			}
			markCtx, markCancel := context.WithTimeout(parent, 5*time.Second)
			markErr := users.MarkMenuConfigured(markCtx, user.ID, fingerprint)
			markCancel()
			if markErr != nil {
				slog.Warn("save Mini App menu state failed", "user_id", user.ID, "err", markErr)
				return false
			}
		}
		if len(items) < pageSize {
			return true
		}
		afterID = items[len(items)-1].ID
	}
}

func permanentTelegramMenuError(err error) bool {
	if err == nil {
		return false
	}
	var telegramError *tgbotapi.Error
	if errors.As(err, &telegramError) {
		return telegramError.Code == 400 || telegramError.Code == 403 || telegramError.Code == 404
	}
	message := err.Error()
	return strings.HasSuffix(message, "(400)") ||
		strings.HasSuffix(message, "(403)") ||
		strings.HasSuffix(message, "(404)")
}

func telegramErrorHandler(limiter *telegramlimit.Limiter, guards ...tgbotapi.MiddlewareFunc) func(error, tgbotapi.Context) {
	return func(err error, ctx tgbotapi.Context) {
		limiter.Observe(err)
		handler := func(current tgbotapi.Context) error {
			botpkg.HandleError(err, current, limiter)
			return nil
		}
		for i := len(guards) - 1; i >= 0; i-- {
			handler = guards[i](handler)
		}
		if guardErr := handler(ctx); guardErr != nil {
			slog.Error("telegram error response suppressed", "err", guardErr)
		}
	}
}

func requireTelegram(parent context.Context, scope messenger.Scope) tgbotapi.MiddlewareFunc {
	return func(next tgbotapi.HandlerFunc) tgbotapi.HandlerFunc {
		return func(current tgbotapi.Context) error {
			ctx, cancel := context.WithTimeout(parent, 3*time.Second)
			enabled, err := scope.Enabled(ctx)
			cancel()
			if err != nil || !enabled {
				return err
			}
			return next(current)
		}
	}
}
