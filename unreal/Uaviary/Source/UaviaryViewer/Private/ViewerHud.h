#pragma once

#include "CoreMinimal.h"
#include "Blueprint/UserWidget.h"
#include "ViewerWidgets.h"
#include "ViewerHud.generated.h"

class USizeBox;
class UTextBlock;
class UStripWidget;
class UViewerPicture;

/** The viewer's screen: the level on the left with the flight's details over it, the strips, time line and buttons below,
 *  and the pictures and jumps in a side bar on the right. It only lays out its parts. The viewer feeds them. */
UCLASS()
class UViewerHud : public UUserWidget
{
	GENERATED_BODY()

public:
	UViewerTopLine* TopLine() { Build(); return TopLineWidget; }
	UViewerValuesPanel* Values() { Build(); return ValuesWidget; }
	UViewerPicture* Camera() { Build(); return CameraWidget; }
	UViewerPicture* Depth() { Build(); return DepthWidget; }
	UTimelineWidget* Timeline() { Build(); return TimelineWidget; }
	UViewerTransport* Transport() { Build(); return TransportWidget; }
	UStripWidget* SpeedStrip() { Build(); return SpeedWidget; }
	UStripWidget* ClearanceStrip() { Build(); return ClearanceWidget; }
	UViewerJumpBar* JumpBar() { Build(); return JumpBarWidget; }
	UViewerActionButton* HelpButton() { Build(); return HelpButtonWidget; }
	UViewerActionButton* CloseButton() { Build(); return CloseButtonWidget; }
	UViewerOrbitArea* OrbitArea() { Build(); return OrbitAreaWidget; }

	void SetCovered(bool bCovered);
	void ShowHelp(bool bShow);
	void ShowSidebar(bool bShow);
	void ShowDepth(bool bShow);
	/** Whether there is a depth picture at this moment. */
	void SetDepthNow(bool bNow);
	void SetDetailsOpen(bool bOpen);
	/** The part of the window's width and height that shows the level. */
	FVector2D MainShare() const;

	/** The shape of the drone's camera pictures. */
	static constexpr float PictureAspect = 640.f / 374.f;

protected:
	virtual TSharedRef<SWidget> RebuildWidget() override;

private:
	void Build();
	void SetSidebarWidth(float Width);

	UPROPERTY(Transient) TObjectPtr<UViewerTopLine> TopLineWidget;
	UPROPERTY(Transient) TObjectPtr<UViewerValuesPanel> ValuesWidget;
	UPROPERTY(Transient) TObjectPtr<UViewerPicture> CameraWidget;
	UPROPERTY(Transient) TObjectPtr<UViewerPicture> DepthWidget;
	UPROPERTY(Transient) TObjectPtr<UTimelineWidget> TimelineWidget;
	UPROPERTY(Transient) TObjectPtr<UViewerTransport> TransportWidget;
	UPROPERTY(Transient) TObjectPtr<UStripWidget> SpeedWidget;
	UPROPERTY(Transient) TObjectPtr<UStripWidget> ClearanceWidget;
	UPROPERTY(Transient) TObjectPtr<UViewerJumpBar> JumpBarWidget;
	UPROPERTY(Transient) TObjectPtr<UViewerActionButton> HelpButtonWidget;
	UPROPERTY(Transient) TObjectPtr<UViewerActionButton> CloseButtonWidget;
	UPROPERTY(Transient) TObjectPtr<UViewerOrbitArea> OrbitAreaWidget;
	UPROPERTY(Transient) TObjectPtr<UWidget> HelpWidget;
	UPROPERTY(Transient) TObjectPtr<UWidget> SplitterWidget;
	UPROPERTY(Transient) TObjectPtr<UWidget> MainArea;
	UPROPERTY(Transient) TObjectPtr<UWidget> DepthPart;
	UPROPERTY(Transient) TObjectPtr<UTextBlock> DepthCaption;
	UPROPERTY(Transient) TObjectPtr<USizeBox> SidebarBox;
	UPROPERTY(Transient) TArray<TObjectPtr<USizeBox>> PictureBoxes;
	float SidebarWidth = 420.f;
	bool bDetailsOpen = false;
};
