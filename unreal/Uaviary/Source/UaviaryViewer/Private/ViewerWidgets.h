#pragma once

#include "CoreMinimal.h"
#include "Blueprint/UserWidget.h"
#include "ViewerWidgets.generated.h"

class UButton;
class UHorizontalBox;
class UPanelWidget;
class UTextBlock;
class UVerticalBox;

/** What the viewer's keys and buttons do. */
enum class EViewerAction : uint8
{
	Start, Back5, PreviousDecision, PlayPause, NextDecision, Forward5, Slower, Faster, Picture, DroneEye, OrbitView, Help,
	JumpLowestClearance, JumpFirstContact, Close
};

DECLARE_DELEGATE_OneParam(FViewerActionDelegate, EViewerAction);
DECLARE_DELEGATE_OneParam(FViewerSeekDelegate, double /*T*/);
DECLARE_DELEGATE_OneParam(FViewerDragDelegate, float /*DeltaX, slate units*/);
DECLARE_DELEGATE(FViewerToggleDelegate);
DECLARE_DELEGATE_OneParam(FViewerOrbitDragDelegate, FVector2D /*pixels*/);
DECLARE_DELEGATE_OneParam(FViewerWheelDelegate, float /*notches, + away from the player*/);

/** The level's view, behind the details: a left drag on it turns the orbit camera, the wheel moves it closer or
 *  farther. Paints nothing; the widgets over it get their own clicks first. */
UCLASS()
class UViewerOrbitArea : public UUserWidget
{
	GENERATED_BODY()

public:
	FViewerOrbitDragDelegate OnDrag;
	FViewerWheelDelegate OnWheel;

protected:
	virtual TSharedRef<SWidget> RebuildWidget() override;
	virtual FReply NativeOnMouseButtonDown(const FGeometry& Geometry, const FPointerEvent& Event) override;
	virtual FReply NativeOnMouseMove(const FGeometry& Geometry, const FPointerEvent& Event) override;
	virtual FReply NativeOnMouseButtonUp(const FGeometry& Geometry, const FPointerEvent& Event) override;
	virtual void NativeOnMouseCaptureLost(const FCaptureLostEvent& Event) override;
	virtual FReply NativeOnMouseWheel(const FGeometry& Geometry, const FPointerEvent& Event) override;

private:
	bool bDragging = false;
};

/** A chevron, painted: pointing right when closed, down when open (the accordion's mark). */
UCLASS()
class UViewerChevron : public UUserWidget
{
	GENERATED_BODY()

public:
	void SetOpen(bool bInOpen) { bOpen = bInOpen; }

protected:
	virtual TSharedRef<SWidget> RebuildWidget() override;
	virtual int32 NativePaint(const FPaintArgs& Args, const FGeometry& Geometry, const FSlateRect& CullingRect,
		FSlateWindowElementList& OutDrawElements, int32 LayerId, const FWidgetStyle& WidgetStyle, bool bParentEnabled) const override;

private:
	bool bOpen = false;
};

/** Which flight and which moment. A click anywhere on it opens or closes the details below. */
UCLASS()
class UViewerTopLine : public UUserWidget
{
	GENERATED_BODY()

public:
	void SetLine(const FString& Title, const FString& Moment);
	void SetOpen(bool bOpen);

	FViewerToggleDelegate OnToggle;

protected:
	virtual TSharedRef<SWidget> RebuildWidget() override;
	virtual FReply NativeOnMouseButtonDown(const FGeometry& Geometry, const FPointerEvent& Event) override;

private:
	void Build();
	UPROPERTY(Transient) TObjectPtr<UViewerChevron> Chevron;
	UPROPERTY(Transient) TObjectPtr<UTextBlock> TitleText;
	UPROPERTY(Transient) TObjectPtr<UTextBlock> MomentText;
};

/** The splitter between the level's view and the side bar: a grip that reports how far it is dragged. */
UCLASS()
class UViewerSplitter : public UUserWidget
{
	GENERATED_BODY()

public:
	static constexpr float Width = 8.f;
	FViewerDragDelegate OnDrag;

protected:
	virtual TSharedRef<SWidget> RebuildWidget() override;
	virtual int32 NativePaint(const FPaintArgs& Args, const FGeometry& Geometry, const FSlateRect& CullingRect,
		FSlateWindowElementList& OutDrawElements, int32 LayerId, const FWidgetStyle& WidgetStyle, bool bParentEnabled) const override;
	virtual FReply NativeOnMouseButtonDown(const FGeometry& Geometry, const FPointerEvent& Event) override;
	virtual FReply NativeOnMouseMove(const FGeometry& Geometry, const FPointerEvent& Event) override;
	virtual FReply NativeOnMouseButtonUp(const FGeometry& Geometry, const FPointerEvent& Event) override;

private:
	virtual void NativeOnMouseCaptureLost(const FCaptureLostEvent& Event) override;
	bool bDragging = false;
	float LastX = 0.f;
};

/** One line of the details. */
struct FViewerValueRow
{
	FString Label;
	FString Text;
	FLinearColor Colour = FLinearColor::White;
};

/** The values at this moment. */
UCLASS()
class UViewerValuesPanel : public UUserWidget
{
	GENERATED_BODY()

public:
	void SetRows(const TArray<FViewerValueRow>& Rows);

protected:
	virtual TSharedRef<SWidget> RebuildWidget() override;

private:
	void Build();
	UPROPERTY(Transient) TObjectPtr<UVerticalBox> Column;
	UPROPERTY(Transient) TArray<TObjectPtr<UTextBlock>> Labels;
	UPROPERTY(Transient) TArray<TObjectPtr<UTextBlock>> Values;
};

/** The flight's time line, with decisions, contacts and where the viewer is. A click or drag goes there. */
UCLASS()
class UTimelineWidget : public UUserWidget
{
	GENERATED_BODY()

public:
	struct FMark
	{
		double T = 0.;
		FLinearColor Colour;
		float Height = 1.f;     // share of the bar's height
	};

	void SetRange(double InStart, double InEnd, TArray<FMark>&& InMarks);
	void SetTime(double InT) { T = InT; }

	FViewerSeekDelegate OnSeek;

protected:
	virtual int32 NativePaint(const FPaintArgs& Args, const FGeometry& Geometry, const FSlateRect& CullingRect,
		FSlateWindowElementList& OutDrawElements, int32 LayerId, const FWidgetStyle& WidgetStyle, bool bParentEnabled) const override;
	virtual FReply NativeOnMouseButtonDown(const FGeometry& Geometry, const FPointerEvent& Event) override;
	virtual FReply NativeOnMouseMove(const FGeometry& Geometry, const FPointerEvent& Event) override;
	virtual FReply NativeOnMouseButtonUp(const FGeometry& Geometry, const FPointerEvent& Event) override;
	virtual void NativeOnMouseCaptureLost(const FCaptureLostEvent& Event) override;
	virtual TSharedRef<SWidget> RebuildWidget() override;

private:
	double TimeAt(const FGeometry& Geometry, const FPointerEvent& Event) const;
	double Start = 0., End = 1., T = 0.;
	TArray<FMark> Marks;
	bool bDragging = false;
};

/** The transport's pictures, painted (no font has them all): play, pause, a turtle (slower), a rabbit (faster). */
enum class EViewerIcon : uint8 { Play, Pause, Turtle, Rabbit };

UCLASS()
class UViewerIcon : public UUserWidget
{
	GENERATED_BODY()

public:
	void SetIcon(EViewerIcon InIcon) { Icon = InIcon; }

protected:
	virtual TSharedRef<SWidget> RebuildWidget() override;
	virtual int32 NativePaint(const FPaintArgs& Args, const FGeometry& Geometry, const FSlateRect& CullingRect,
		FSlateWindowElementList& OutDrawElements, int32 LayerId, const FWidgetStyle& WidgetStyle, bool bParentEnabled) const override;

private:
	EViewerIcon Icon = EViewerIcon::Play;
};

/** One transport button: a label or an icon, and the action it asks for. */
UCLASS()
class UViewerActionButton : public UUserWidget
{
	GENERATED_BODY()

public:
	void Setup(EViewerAction InAction, const FString& Label, const FString& Tip);
	/** As Setup, with a painted icon instead of a label. */
	void SetupIcon(EViewerAction InAction, EViewerIcon InIcon, const FString& Tip);
	void SetLabel(const FString& Label);
	void SetIcon(EViewerIcon InIcon);

	FViewerActionDelegate OnAction;

protected:
	virtual TSharedRef<SWidget> RebuildWidget() override;

private:
	void Build();
	UFUNCTION()
	void HandleClicked();

	EViewerAction Action = EViewerAction::PlayPause;
	UPROPERTY(Transient) TObjectPtr<UButton> Button;
	UPROPERTY(Transient) TObjectPtr<UTextBlock> LabelText;
	UPROPERTY(Transient) TObjectPtr<UViewerIcon> IconWidget;
};

/** The row of transport buttons, the keys' twins; the playback rate between the turtle and the rabbit. */
UCLASS()
class UViewerTransport : public UUserWidget
{
	GENERATED_BODY()

public:
	void SetPlaying(bool bPlaying);
	void SetRate(double Rate);

	FViewerActionDelegate OnAction;

protected:
	virtual TSharedRef<SWidget> RebuildWidget() override;

private:
	void Build();
	UPROPERTY(Transient) TObjectPtr<UViewerActionButton> PlayButton;
	UPROPERTY(Transient) TObjectPtr<UTextBlock> RateText;
};

/** The jumps to moments worth seeing, and what the last one found. */
UCLASS()
class UViewerJumpBar : public UUserWidget
{
	GENERATED_BODY()

public:
	void SetNote(const FString& Note);
	/** Whether to offer the jump to a sphere. A flight without a course has none. */
	void OfferSpheres(bool bOffer);
	bool OffersSpheres() const;

	FViewerActionDelegate OnAction;

protected:
	virtual TSharedRef<SWidget> RebuildWidget() override;

private:
	void Build();
	UPROPERTY(Transient) TObjectPtr<UViewerActionButton> SphereButton;
	UPROPERTY(Transient) TObjectPtr<UTextBlock> NoteText;
};
