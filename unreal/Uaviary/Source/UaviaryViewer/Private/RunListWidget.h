#pragma once

#include "CoreMinimal.h"
#include "Blueprint/UserWidget.h"
#include "UaviaryViewer.h"
#include "RunListWidget.generated.h"

class UButton;
class UTextBlock;
class UVerticalBox;

/** One recording to choose. */
UCLASS()
class URunButton : public UUserWidget
{
	GENERATED_BODY()

public:
	void Setup(const UaviaryViewer::FRun& Run, FSimpleDelegate OnChosen);

private:
	UFUNCTION() void HandleClicked();
	FSimpleDelegate Chosen;
};

/** The start screen of uaviary:watch without a recording: the sample runs and your own flights. */
UCLASS()
class URunListWidget : public UUserWidget
{
	GENERATED_BODY()

public:
	DECLARE_DELEGATE_OneParam(FChosen, const FString& /*Folder*/);
	FChosen OnChosen;

	void Add(const FString& Heading, const TArray<UaviaryViewer::FRun>& Runs, const FString& EmptyNote);
	void SetProblem(const FString& Text);
	/** Every line of text shown, for the tests. */
	TArray<FString> Lines() const;

protected:
	virtual TSharedRef<SWidget> RebuildWidget() override;

private:
	void Build();
	UPROPERTY(Transient) TObjectPtr<UVerticalBox> Column;
	UPROPERTY(Transient) TObjectPtr<UTextBlock> Problem;
};
