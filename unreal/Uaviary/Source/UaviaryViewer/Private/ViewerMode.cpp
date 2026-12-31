#include "ViewerMode.h"

#include "Engine/World.h"
#include "GameFramework/PlayerController.h"
#include "GameFramework/SpectatorPawn.h"
#include "Misc/CommandLine.h"
#include "Misc/Parse.h"
#include "RunListWidget.h"
#include "TimerManager.h"
#include "UaviaryViewer.h"
#include "UnrealClient.h"

DEFINE_LOG_CATEGORY_STATIC(LogUaviaryViewer, Log, All);

namespace
{
	FString Option(const TCHAR* Name)
	{
		FString Value;
		FParse::Value(FCommandLine::Get(), Name, Value);
		return Value;
	}
}

AViewerMode::AViewerMode()
{
	DefaultPawnClass = ASpectatorPawn::StaticClass();
}

void AViewerMode::BeginPlay()
{
	Super::BeginPlay();
	// The player exists from the next frame on.
	GetWorldTimerManager().SetTimerForNextTick(FTimerDelegate::CreateWeakLambda(this, [this]
	{
		if (APlayerController* Player = GetWorld()->GetFirstPlayerController())
		{
			Player->SetInputMode(FInputModeGameAndUI().SetHideCursorDuringCapture(false));
			Player->bShowMouseCursor = true;
		}
		const FString Folder = Option(TEXT("UaviaryWatch="));
		if (Folder.IsEmpty())
		{
			ShowList(FString());
		}
		else
		{
			Open(Folder, false);
		}
		if (const FString File = Option(TEXT("UaviaryPicture=")); !File.IsEmpty())
		{
			// Give the level's textures and light time to settle.
			FTimerHandle Later;
			GetWorldTimerManager().SetTimer(Later, FTimerDelegate::CreateWeakLambda(this, [this, File] { TakePicture(File); }), 6.f, false);
		}
	}));
}

void AViewerMode::Open(const FString& Folder, bool bFromList)
{
	UaviaryViewer::FWatch Options;
	Options.Folder = Folder;
	double At = 0.;
	if (FParse::Value(FCommandLine::Get(), TEXT("UaviaryWatchAt="), At))
	{
		Options.At = At;
	}
	Options.OnClosed.BindWeakLambda(this, [this, bFromList]
	{
		if (bFromList)
		{
			ShowList(FString());
		}
		else
		{
			FPlatformMisc::RequestExit(false);
		}
	});
	FString Error;
	if (UaviaryViewer::Watch(*GetWorld(), Options, Error))
	{
		UE_LOG(LogUaviaryViewer, Display, TEXT("Watching %s"), *Folder);
		if (List)
		{
			List->RemoveFromParent();
			List = nullptr;
		}
		return;
	}
	UE_LOG(LogUaviaryViewer, Error, TEXT("Cannot watch %s: %s"), *Folder, *Error);
	ShowList(FString::Printf(TEXT("Cannot watch this run: %s"), *Error));
}

void AViewerMode::ShowList(const FString& Problem)
{
	APlayerController* Player = GetWorld()->GetFirstPlayerController();
	if (!Player)
	{
		return;
	}
	if (List)
	{
		List->RemoveFromParent();
	}
	List = CreateWidget<URunListWidget>(Player);
	List->OnChosen.BindWeakLambda(this, [this](const FString& Folder) { Open(Folder, true); });
	TArray<UaviaryViewer::FRun> Samples;
	FString Unusable;
	UaviaryViewer::ListSamples(Option(TEXT("UaviarySamples=")), Samples, Unusable);
	List->SetProblem(Problem);
	List->Add(TEXT("Sample runs"), Samples, Unusable.IsEmpty() ? TEXT("There are no sample runs yet.") : Unusable);
	List->Add(TEXT("Your flights"), UaviaryViewer::ListFlights(Option(TEXT("UaviaryFlights="))), TEXT("You have not recorded a flight yet."));
	List->AddToViewport();
}

void AViewerMode::TakePicture(const FString& File)
{
	FScreenshotRequest::RequestScreenshot(File, true, false);
	FTimerHandle Later;
	GetWorldTimerManager().SetTimer(Later, FTimerDelegate::CreateLambda([] { FPlatformMisc::RequestExit(false); }), 2.f, false);
}
