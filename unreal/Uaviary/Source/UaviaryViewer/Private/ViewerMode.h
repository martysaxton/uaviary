#pragma once

#include "CoreMinimal.h"
#include "GameFramework/GameModeBase.h"
#include "ViewerMode.generated.h"

class URunListWidget;

/** Runs a level only to watch recordings, without a simulator. uaviary:watch starts it with
 *  -UaviaryWatch=<folder>, or -UaviarySamples=<samples.json> and -UaviaryFlights=<folder> for a list to choose from.
 *  -UaviaryWatchAt=<seconds> starts paused there, and -UaviaryPicture=<file.png> saves the screen and stops. */
UCLASS()
class AViewerMode : public AGameModeBase
{
	GENERATED_BODY()

public:
	AViewerMode();
	virtual void BeginPlay() override;

private:
	void Open(const FString& Folder, bool bFromList);
	void ShowList(const FString& Problem);
	void TakePicture(const FString& File);

	UPROPERTY(Transient) TObjectPtr<URunListWidget> List;
};
