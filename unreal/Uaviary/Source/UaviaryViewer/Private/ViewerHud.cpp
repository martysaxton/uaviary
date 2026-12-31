#include "ViewerHud.h"

#include "Blueprint/WidgetTree.h"
#include "Components/Border.h"
#include "Components/HorizontalBox.h"
#include "Components/HorizontalBoxSlot.h"
#include "Components/Overlay.h"
#include "Components/OverlaySlot.h"
#include "Components/SizeBox.h"
#include "Components/Spacer.h"
#include "Components/TextBlock.h"
#include "Components/VerticalBox.h"
#include "Components/VerticalBoxSlot.h"
#include "StripWidget.h"
#include "ViewerPicture.h"
#include "ViewerStyle.h"

namespace
{
	constexpr float SidebarMinWidth = 220.f;
	constexpr float SidebarMaxShare = 0.6f;
	constexpr float SidebarPadding = 10.f;

	const TCHAR* const Help =
		TEXT("Space   play or pause\n")
		TEXT("J  L    5 seconds back or forward\n")
		TEXT(",  .    one decision back or forward\n")
		TEXT("[  ]    slower or faster\n")
		TEXT("Home    back to the start\n")
		TEXT("E       look through the drone's camera\n")
		TEXT("O       look at the drone from behind\n")
		TEXT("P       hide or show the side bar\n")
		TEXT("H       this help\n")
		TEXT("Esc     close the recording\n\n")
		TEXT("Drag in the scene to look around. The wheel moves closer or farther.\n")
		TEXT("Click the title for details. Click a line below the scene to go to that moment.\n\n")
		TEXT("Arrows show 1 m for each m/s:\n")
		TEXT("green   the velocity the pilot chose\n")
		TEXT("blue    the drone's real velocity\n\n")
		TEXT("Playback stops once at the first contact.\n")
		TEXT("The scene is drawn again from the recorded path. It is not a video.");
}

TSharedRef<SWidget> UViewerHud::RebuildWidget()
{
	Build();
	return Super::RebuildWidget();
}

void UViewerHud::Build()
{
	if (!WidgetTree || WidgetTree->RootWidget)
	{
		return;
	}
	auto Column = [this]
	{
		UVerticalBox* Made = WidgetTree->ConstructWidget<UVerticalBox>();
		Made->SetVisibility(ESlateVisibility::SelfHitTestInvisible);
		return Made;
	};
	UHorizontalBox* Root = WidgetTree->ConstructWidget<UHorizontalBox>();
	Root->SetVisibility(ESlateVisibility::SelfHitTestInvisible);
	UVerticalBox* Left = Column();
	Root->AddChildToHorizontalBox(Left)->SetSize(FSlateChildSize(ESlateSizeRule::Fill));

	// The level, behind the details.
	UOverlay* Main = WidgetTree->ConstructWidget<UOverlay>();
	Main->SetVisibility(ESlateVisibility::SelfHitTestInvisible);
	MainArea = Main;
	Left->AddChildToVerticalBox(Main)->SetSize(FSlateChildSize(ESlateSizeRule::Fill));
	OrbitAreaWidget = WidgetTree->ConstructWidget<UViewerOrbitArea>();
	UOverlaySlot* OrbitSlot = Main->AddChildToOverlay(OrbitAreaWidget);
	OrbitSlot->SetHorizontalAlignment(HAlign_Fill);
	OrbitSlot->SetVerticalAlignment(VAlign_Fill);
	UVerticalBox* Upper = Column();
	TopLineWidget = WidgetTree->ConstructWidget<UViewerTopLine>();
	TopLineWidget->OnToggle.BindWeakLambda(this, [this] { SetDetailsOpen(!bDetailsOpen); });
	ValuesWidget = WidgetTree->ConstructWidget<UViewerValuesPanel>();
	Upper->AddChildToVerticalBox(TopLineWidget);
	Upper->AddChildToVerticalBox(ValuesWidget)->SetPadding(FMargin(0.f, 2.f, 0.f, 0.f));
	UBorder* HelpPanel = ViewerStyle::MakePanel(WidgetTree);
	HelpPanel->SetPadding(FMargin(10.f, 6.f));
	HelpPanel->SetContent(ViewerStyle::MakeText(WidgetTree, Help));
	HelpPanel->SetVisibility(ESlateVisibility::Collapsed);
	HelpWidget = HelpPanel;
	Upper->AddChildToVerticalBox(HelpPanel)->SetPadding(FMargin(0.f, 6.f, 0.f, 0.f));
	UOverlaySlot* UpperSlot = Main->AddChildToOverlay(Upper);
	UpperSlot->SetHorizontalAlignment(HAlign_Left);
	UpperSlot->SetVerticalAlignment(VAlign_Top);
	UpperSlot->SetPadding(FMargin(16.f));

	// Under the level: the strips share the time line's axis.
	UBorder* Pane = ViewerStyle::MakePanel(WidgetTree);
	Pane->SetPadding(FMargin(8.f, 6.f));
	UVerticalBox* Lower = Column();
	auto Strip = [&](const TCHAR* Name, const TCHAR* Unit, const FLinearColor& Colour, const TCHAR* Empty, double Ceiling)
	{
		UStripWidget* Made = WidgetTree->ConstructWidget<UStripWidget>();
		Made->Setup(Name, Unit, Colour, Empty, Ceiling);
		Lower->AddChildToVerticalBox(Made)->SetPadding(FMargin(0.f, 0.f, 0.f, 2.f));
		return Made;
	};
	SpeedWidget = Strip(TEXT("Speed"), TEXT("m/s"), ViewerStyle::Actual(), TEXT(""), 0.);
	ClearanceWidget = Strip(TEXT("Distance to the nearest sphere"), TEXT("m"), ViewerStyle::Text(), TEXT("this flight has no spheres"), 5.);
	TimelineWidget = WidgetTree->ConstructWidget<UTimelineWidget>();
	Lower->AddChildToVerticalBox(TimelineWidget)->SetPadding(FMargin(0.f, 2.f, 0.f, 6.f));
	TransportWidget = WidgetTree->ConstructWidget<UViewerTransport>();
	Lower->AddChildToVerticalBox(TransportWidget);
	Pane->SetContent(Lower);
	Left->AddChildToVerticalBox(Pane)->SetSize(FSlateChildSize(ESlateSizeRule::Automatic));

	UViewerSplitter* Splitter = WidgetTree->ConstructWidget<UViewerSplitter>();
	Splitter->OnDrag.BindWeakLambda(this, [this](float DeltaX) { SetSidebarWidth(SidebarWidth - DeltaX); });
	SplitterWidget = Splitter;
	Root->AddChildToHorizontalBox(Splitter)->SetSize(FSlateChildSize(ESlateSizeRule::Automatic));

	SidebarBox = WidgetTree->ConstructWidget<USizeBox>();
	UBorder* Sidebar = ViewerStyle::MakePanel(WidgetTree);
	Sidebar->SetPadding(FMargin(SidebarPadding));
	UVerticalBox* Side = Column();
	auto Picture = [&](const TCHAR* Caption, TObjectPtr<UViewerPicture>& Out)
	{
		UVerticalBox* Part = Column();
		UTextBlock* Label = ViewerStyle::MakeText(WidgetTree, Caption);
		Label->SetColorAndOpacity(FSlateColor(ViewerStyle::QuietText()));
		Part->AddChildToVerticalBox(Label)->SetPadding(FMargin(0.f, 0.f, 0.f, 4.f));
		USizeBox* Box = WidgetTree->ConstructWidget<USizeBox>();
		Out = WidgetTree->ConstructWidget<UViewerPicture>();
		Box->SetContent(Out);
		PictureBoxes.Add(Box);
		Part->AddChildToVerticalBox(Box);
		Side->AddChildToVerticalBox(Part)->SetPadding(FMargin(0.f, 0.f, 0.f, 14.f));
		return Part;
	};
	Picture(TEXT("The drone's camera, drawn again"), CameraWidget);
	DepthPart = Picture(TEXT("The pilot's depth picture"), DepthWidget);
	DepthCaption = CastChecked<UTextBlock>(CastChecked<UVerticalBox>(DepthPart)->GetChildAt(0));
	JumpBarWidget = WidgetTree->ConstructWidget<UViewerJumpBar>();
	Side->AddChildToVerticalBox(JumpBarWidget);
	Side->AddChildToVerticalBox(WidgetTree->ConstructWidget<USpacer>())->SetSize(FSlateChildSize(ESlateSizeRule::Fill));
	auto Button = [&](EViewerAction Action, const TCHAR* Label, const TCHAR* Tip)
	{
		UViewerActionButton* Made = WidgetTree->ConstructWidget<UViewerActionButton>();
		Made->Setup(Action, Label, Tip);
		Side->AddChildToVerticalBox(Made)->SetPadding(FMargin(0.f, 6.f, 0.f, 0.f));
		return Made;
	};
	HelpButtonWidget = Button(EViewerAction::Help, TEXT("Help"), TEXT("Every key (H)"));
	CloseButtonWidget = Button(EViewerAction::Close, TEXT("Close"), TEXT("Close the recording (Esc)"));
	Sidebar->SetContent(Side);
	SidebarBox->SetContent(Sidebar);
	Root->AddChildToHorizontalBox(SidebarBox)->SetSize(FSlateChildSize(ESlateSizeRule::Automatic));

	WidgetTree->RootWidget = Root;
	SetSidebarWidth(SidebarWidth);
	SetDetailsOpen(false);
}

void UViewerHud::SetDetailsOpen(bool bOpen)
{
	bDetailsOpen = bOpen;
	TopLineWidget->SetOpen(bOpen);
	ValuesWidget->SetVisibility(bOpen ? ESlateVisibility::SelfHitTestInvisible : ESlateVisibility::Collapsed);
}

void UViewerHud::SetSidebarWidth(float Width)
{
	const float Total = GetCachedGeometry().GetLocalSize().X;
	const float Most = Total > 1.f ? FMath::Max(SidebarMinWidth, Total * SidebarMaxShare) : 4000.f;
	SidebarWidth = FMath::Clamp(Width, SidebarMinWidth, Most);
	SidebarBox->SetWidthOverride(SidebarWidth);
	const float Inner = SidebarWidth - 2.f * SidebarPadding;
	for (USizeBox* Box : PictureBoxes)
	{
		Box->SetWidthOverride(Inner);
		Box->SetHeightOverride(Inner / PictureAspect);
	}
}

FVector2D UViewerHud::MainShare() const
{
	if (!MainArea)
	{
		return FVector2D(1.);
	}
	const FVector2D Total = GetCachedGeometry().GetLocalSize(), Main = MainArea->GetCachedGeometry().GetLocalSize();
	auto Share = [](double Part, double Whole) { return Whole > 1. && Part > 1. ? FMath::Clamp(Part / Whole, 0.2, 1.) : 1.; };
	return FVector2D(Share(Main.X, Total.X), Share(Main.Y, Total.Y));
}

void UViewerHud::SetCovered(bool bCovered)
{
	SetVisibility(bCovered ? ESlateVisibility::HitTestInvisible : ESlateVisibility::SelfHitTestInvisible);
	SetIsEnabled(!bCovered);
}

void UViewerHud::ShowHelp(bool bShow)
{
	Build();
	HelpWidget->SetVisibility(bShow ? ESlateVisibility::SelfHitTestInvisible : ESlateVisibility::Collapsed);
}

void UViewerHud::ShowSidebar(bool bShow)
{
	Build();
	SidebarBox->SetVisibility(bShow ? ESlateVisibility::SelfHitTestInvisible : ESlateVisibility::Collapsed);
	SplitterWidget->SetVisibility(bShow ? ESlateVisibility::Visible : ESlateVisibility::Collapsed);
}

void UViewerHud::SetDepthNow(bool bNow)
{
	Build();
	DepthCaption->SetText(FText::FromString(bNow ? TEXT("The pilot's depth picture") : TEXT("The pilot's depth picture: none now")));
}

void UViewerHud::ShowDepth(bool bShow)
{
	Build();
	DepthPart->SetVisibility(bShow ? ESlateVisibility::SelfHitTestInvisible : ESlateVisibility::Collapsed);
}
