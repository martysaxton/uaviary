#include "ViewerWidgets.h"

#include "Blueprint/WidgetTree.h"
#include "Components/Border.h"
#include "Components/Button.h"
#include "Components/HorizontalBox.h"
#include "Components/HorizontalBoxSlot.h"
#include "Components/SizeBox.h"
#include "Components/TextBlock.h"
#include "Components/VerticalBox.h"
#include "Components/VerticalBoxSlot.h"
#include "Components/Spacer.h"
#include "Components/WrapBox.h"
#include "Components/WrapBoxSlot.h"
#include "ViewerStyle.h"
#include "Rendering/DrawElements.h"
#include "Styling/CoreStyle.h"
#include "Framework/Application/SlateApplication.h"

// --- the top line ---

TSharedRef<SWidget> UViewerTopLine::RebuildWidget()
{
	Build();
	return Super::RebuildWidget();
}

void UViewerTopLine::Build()
{
	if (!WidgetTree || WidgetTree->RootWidget)
	{
		return;
	}
	UBorder* Back = ViewerStyle::MakePanel(WidgetTree);
	Back->SetPadding(FMargin(10.f, 6.f));
	UVerticalBox* Column = WidgetTree->ConstructWidget<UVerticalBox>();
	UHorizontalBox* TitleRow = WidgetTree->ConstructWidget<UHorizontalBox>();
	Chevron = WidgetTree->ConstructWidget<UViewerChevron>();
	UHorizontalBoxSlot* ChevronSlot = TitleRow->AddChildToHorizontalBox(Chevron);
	ChevronSlot->SetVerticalAlignment(VAlign_Center);
	ChevronSlot->SetPadding(FMargin(0.f, 0.f, 8.f, 0.f));
	TitleText = ViewerStyle::MakeText(WidgetTree, FString(), ViewerStyle::ETextSize::Heading);
	TitleRow->AddChildToHorizontalBox(TitleText)->SetVerticalAlignment(VAlign_Center);
	MomentText = ViewerStyle::MakeText(WidgetTree, FString());
	Column->AddChildToVerticalBox(TitleRow);
	Column->AddChildToVerticalBox(MomentText)->SetPadding(FMargin(24.f, 0.f, 0.f, 0.f));
	Back->SetContent(Column);
	WidgetTree->RootWidget = Back;
	// The whole header is the accordion's handle.
	SetVisibility(ESlateVisibility::Visible);
	SetCursor(EMouseCursor::Hand);
	SetToolTipText(FText::FromString(TEXT("Show or hide the details")));
}

void UViewerTopLine::SetOpen(bool bOpen)
{
	Build();
	Chevron->SetOpen(bOpen);
}

FReply UViewerTopLine::NativeOnMouseButtonDown(const FGeometry& Geometry, const FPointerEvent& Event)
{
	if (Event.GetEffectingButton() != EKeys::LeftMouseButton)
	{
		return FReply::Unhandled();
	}
	OnToggle.ExecuteIfBound();
	return FReply::Handled();
}

// --- the chevron ---

TSharedRef<SWidget> UViewerChevron::RebuildWidget()
{
	if (WidgetTree && !WidgetTree->RootWidget)
	{
		USizeBox* Size = WidgetTree->ConstructWidget<USizeBox>();
		Size->SetWidthOverride(22.f);
		Size->SetHeightOverride(22.f);
		WidgetTree->RootWidget = Size;
	}
	return Super::RebuildWidget();
}

int32 UViewerChevron::NativePaint(const FPaintArgs& Args, const FGeometry& Geometry, const FSlateRect& CullingRect,
	FSlateWindowElementList& OutDrawElements, int32 LayerId, const FWidgetStyle& WidgetStyle, bool bParentEnabled) const
{
	const FVector2f Size(Geometry.GetLocalSize());
	const float S = FMath::Min(Size.X, Size.Y);
	const FVector2f Centre = Size * 0.5f;
	// A "v" pointing down when open, a ">" pointing right when closed.
	const TArray<FVector2f> Points = bOpen
		? TArray<FVector2f>{Centre + FVector2f(-0.35f * S, -0.18f * S), Centre + FVector2f(0.f, 0.18f * S), Centre + FVector2f(0.35f * S, -0.18f * S)}
		: TArray<FVector2f>{Centre + FVector2f(-0.18f * S, -0.35f * S), Centre + FVector2f(0.18f * S, 0.f), Centre + FVector2f(-0.18f * S, 0.35f * S)};
	FSlateDrawElement::MakeLines(OutDrawElements, LayerId, Geometry.ToPaintGeometry(), Points, ESlateDrawEffect::None,
		ViewerStyle::Accent(), true, 3.f);
	return Super::NativePaint(Args, Geometry, CullingRect, OutDrawElements, LayerId + 1, WidgetStyle, bParentEnabled);
}

// --- the orbit area ---

TSharedRef<SWidget> UViewerOrbitArea::RebuildWidget()
{
	if (WidgetTree && !WidgetTree->RootWidget)
	{
		WidgetTree->RootWidget = WidgetTree->ConstructWidget<USizeBox>();
		SetVisibility(ESlateVisibility::Visible);
	}
	return Super::RebuildWidget();
}

FReply UViewerOrbitArea::NativeOnMouseButtonDown(const FGeometry& Geometry, const FPointerEvent& Event)
{
	if (Event.GetEffectingButton() != EKeys::LeftMouseButton)
	{
		return FReply::Unhandled();
	}
	bDragging = true;
	// The pointer hidden and held while dragging, its raw movement read, and put back where it was on release.
	const TSharedRef<SWidget> Self = TakeWidget();
	return FReply::Handled().CaptureMouse(Self).UseHighPrecisionMouseMovement(Self);
}

FReply UViewerOrbitArea::NativeOnMouseMove(const FGeometry& Geometry, const FPointerEvent& Event)
{
	if (!bDragging)
	{
		return FReply::Unhandled();
	}
	OnDrag.ExecuteIfBound(FVector2D(Event.GetCursorDelta()));
	return FReply::Handled();
}

FReply UViewerOrbitArea::NativeOnMouseButtonUp(const FGeometry& Geometry, const FPointerEvent& Event)
{
	if (!bDragging || Event.GetEffectingButton() != EKeys::LeftMouseButton)
	{
		return FReply::Unhandled();
	}
	bDragging = false;
	FSlateApplication::Get().SetAllUserFocusToGameViewport();
	return FReply::Handled().ReleaseMouseCapture();
}

void UViewerOrbitArea::NativeOnMouseCaptureLost(const FCaptureLostEvent& Event)
{
	bDragging = false;
	Super::NativeOnMouseCaptureLost(Event);
}

FReply UViewerOrbitArea::NativeOnMouseWheel(const FGeometry& Geometry, const FPointerEvent& Event)
{
	OnWheel.ExecuteIfBound(Event.GetWheelDelta());
	return FReply::Handled();
}

// --- the splitter ---

TSharedRef<SWidget> UViewerSplitter::RebuildWidget()
{
	if (WidgetTree && !WidgetTree->RootWidget)
	{
		USizeBox* Size = WidgetTree->ConstructWidget<USizeBox>();
		Size->SetWidthOverride(Width);
		WidgetTree->RootWidget = Size;
		SetVisibility(ESlateVisibility::Visible);
		SetCursor(EMouseCursor::ResizeLeftRight);
		SetToolTipText(FText::FromString(TEXT("Drag to make the pictures wider or narrower")));
	}
	return Super::RebuildWidget();
}

int32 UViewerSplitter::NativePaint(const FPaintArgs& Args, const FGeometry& Geometry, const FSlateRect& CullingRect,
	FSlateWindowElementList& OutDrawElements, int32 LayerId, const FWidgetStyle& WidgetStyle, bool bParentEnabled) const
{
	const FVector2f Size(Geometry.GetLocalSize());
	const FSlateBrush* White = FCoreStyle::Get().GetBrush(TEXT("WhiteBrush"));
	auto Box = [&](float Left, float Top, float W, float H, const FLinearColor& Colour, int32 Layer)
	{
		FSlateDrawElement::MakeBox(OutDrawElements, Layer, Geometry.ToPaintGeometry(FVector2f(W, H),
			FSlateLayoutTransform(FVector2f(Left, Top))), White, ESlateDrawEffect::None, Colour);
	};
	Box(0.f, 0.f, Size.X, Size.Y, bDragging ? ViewerStyle::Accent() : ViewerStyle::Button(), LayerId);
	for (int32 Dot = -2; Dot <= 2; ++Dot)     // the grip, in the middle
	{
		Box(Size.X * 0.5f - 1.5f, Size.Y * 0.5f + Dot * 8.f - 1.5f, 3.f, 3.f, ViewerStyle::Text(), LayerId + 1);
	}
	return Super::NativePaint(Args, Geometry, CullingRect, OutDrawElements, LayerId + 2, WidgetStyle, bParentEnabled);
}

FReply UViewerSplitter::NativeOnMouseButtonDown(const FGeometry& Geometry, const FPointerEvent& Event)
{
	if (Event.GetEffectingButton() != EKeys::LeftMouseButton)
	{
		return FReply::Unhandled();
	}
	bDragging = true;
	LastX = Event.GetScreenSpacePosition().X;
	return FReply::Handled().CaptureMouse(TakeWidget());
}

FReply UViewerSplitter::NativeOnMouseMove(const FGeometry& Geometry, const FPointerEvent& Event)
{
	if (!bDragging)
	{
		return FReply::Unhandled();
	}
	const float X = Event.GetScreenSpacePosition().X;
	// Screen pixels to the widgets' own units (the DPI scale).
	OnDrag.ExecuteIfBound((X - LastX) / FMath::Max(Geometry.Scale, 0.01f));
	LastX = X;
	return FReply::Handled();
}

FReply UViewerSplitter::NativeOnMouseButtonUp(const FGeometry& Geometry, const FPointerEvent& Event)
{
	if (!bDragging)
	{
		return FReply::Unhandled();
	}
	bDragging = false;
	return FReply::Handled().ReleaseMouseCapture();
}

void UViewerSplitter::NativeOnMouseCaptureLost(const FCaptureLostEvent& Event)
{
	bDragging = false;
	Super::NativeOnMouseCaptureLost(Event);
}

void UViewerTopLine::SetLine(const FString& Title, const FString& Moment)
{
	Build();
	TitleText->SetText(FText::FromString(Title));
	MomentText->SetText(FText::FromString(Moment));
}

// --- the values panel ---

TSharedRef<SWidget> UViewerValuesPanel::RebuildWidget()
{
	Build();
	return Super::RebuildWidget();
}

void UViewerValuesPanel::Build()
{
	if (!WidgetTree || WidgetTree->RootWidget)
	{
		return;
	}
	UBorder* Back = ViewerStyle::MakePanel(WidgetTree);
	Back->SetPadding(FMargin(10.f, 6.f));
	Column = WidgetTree->ConstructWidget<UVerticalBox>();
	Back->SetContent(Column);
	WidgetTree->RootWidget = Back;
}

void UViewerValuesPanel::SetRows(const TArray<FViewerValueRow>& Rows)
{
	Build();
	while (Labels.Num() < Rows.Num())
	{
		UHorizontalBox* Line = WidgetTree->ConstructWidget<UHorizontalBox>();
		UTextBlock* Label = ViewerStyle::MakeText(WidgetTree, FString());
		Label->SetColorAndOpacity(FSlateColor(ViewerStyle::QuietText()));
		USizeBox* LabelBox = WidgetTree->ConstructWidget<USizeBox>();
		LabelBox->SetWidthOverride(165.f);
		LabelBox->SetContent(Label);
		UTextBlock* Value = ViewerStyle::MakeText(WidgetTree, FString());
		Line->AddChildToHorizontalBox(LabelBox);
		Line->AddChildToHorizontalBox(Value);
		Column->AddChildToVerticalBox(Line);
		Labels.Add(Label);
		Values.Add(Value);
	}
	for (int32 Index = 0; Index < Labels.Num(); ++Index)
	{
		const bool bShown = Index < Rows.Num();
		Labels[Index]->GetParent()->GetParent()->SetVisibility(bShown ? ESlateVisibility::SelfHitTestInvisible : ESlateVisibility::Collapsed);
		if (bShown)
		{
			Labels[Index]->SetText(FText::FromString(Rows[Index].Label));
			Values[Index]->SetText(FText::FromString(Rows[Index].Text));
			Values[Index]->SetColorAndOpacity(FSlateColor(Rows[Index].Colour));
		}
	}
}

// --- the time line ---

TSharedRef<SWidget> UTimelineWidget::RebuildWidget()
{
	if (WidgetTree && !WidgetTree->RootWidget)
	{
		// The bar is painted (NativePaint); the size box only gives it its height.
		USizeBox* Size = WidgetTree->ConstructWidget<USizeBox>();
		Size->SetHeightOverride(30.f);
		WidgetTree->RootWidget = Size;
		SetVisibility(ESlateVisibility::Visible);
	}
	return Super::RebuildWidget();
}

void UTimelineWidget::SetRange(double InStart, double InEnd, TArray<FMark>&& InMarks)
{
	Start = InStart;
	End = FMath::Max(InEnd, InStart + 1e-3);
	Marks = MoveTemp(InMarks);
}

int32 UTimelineWidget::NativePaint(const FPaintArgs& Args, const FGeometry& Geometry, const FSlateRect& CullingRect,
	FSlateWindowElementList& OutDrawElements, int32 LayerId, const FWidgetStyle& WidgetStyle, bool bParentEnabled) const
{
	const FVector2D Size = Geometry.GetLocalSize();
	const FSlateBrush* White = FCoreStyle::Get().GetBrush(TEXT("WhiteBrush"));
	auto X = [&](double At) { return static_cast<float>((At - Start) / (End - Start) * Size.X); };
	auto Box = [&](float Left, float Top, float Width, float Height, const FLinearColor& Colour, int32 Layer)
	{
		FSlateDrawElement::MakeBox(OutDrawElements, Layer, Geometry.ToPaintGeometry(FVector2f(Width, Height),
			FSlateLayoutTransform(FVector2f(Left, Top))), White, ESlateDrawEffect::None, Colour);
	};
	Box(0.f, 0.f, Size.X, Size.Y, ViewerStyle::Panel(), LayerId);
	for (const FMark& Mark : Marks)
	{
		const float Height = Size.Y * Mark.Height;
		Box(X(Mark.T), (Size.Y - Height) * 0.5f, 1.f, Height, Mark.Colour, LayerId + 2);
	}
	Box(X(T) - 1.5f, 0.f, 3.f, Size.Y, ViewerStyle::Accent(), LayerId + 3);
	return Super::NativePaint(Args, Geometry, CullingRect, OutDrawElements, LayerId + 4, WidgetStyle, bParentEnabled);
}

double UTimelineWidget::TimeAt(const FGeometry& Geometry, const FPointerEvent& Event) const
{
	const double Share = Geometry.AbsoluteToLocal(Event.GetScreenSpacePosition()).X / FMath::Max(Geometry.GetLocalSize().X, 1.);
	return Start + FMath::Clamp(Share, 0., 1.) * (End - Start);
}

FReply UTimelineWidget::NativeOnMouseButtonDown(const FGeometry& Geometry, const FPointerEvent& Event)
{
	if (Event.GetEffectingButton() != EKeys::LeftMouseButton)
	{
		return FReply::Unhandled();
	}
	bDragging = true;
	OnSeek.ExecuteIfBound(TimeAt(Geometry, Event));
	return FReply::Handled().CaptureMouse(TakeWidget());
}

FReply UTimelineWidget::NativeOnMouseMove(const FGeometry& Geometry, const FPointerEvent& Event)
{
	if (bDragging)
	{
		OnSeek.ExecuteIfBound(TimeAt(Geometry, Event));
		return FReply::Handled();
	}
	return FReply::Unhandled();
}

FReply UTimelineWidget::NativeOnMouseButtonUp(const FGeometry& Geometry, const FPointerEvent& Event)
{
	if (!bDragging)
	{
		return FReply::Unhandled();
	}
	bDragging = false;
	return FReply::Handled().ReleaseMouseCapture();
}

void UTimelineWidget::NativeOnMouseCaptureLost(const FCaptureLostEvent& Event)
{
	bDragging = false;
	Super::NativeOnMouseCaptureLost(Event);
}

// --- the transport ---

TSharedRef<SWidget> UViewerActionButton::RebuildWidget()
{
	Build();
	return Super::RebuildWidget();
}

void UViewerActionButton::Build()
{
	if (!WidgetTree || WidgetTree->RootWidget)
	{
		return;
	}
	Button = ViewerStyle::MakeButton(WidgetTree, FString());
	Button->OnClicked.AddDynamic(this, &UViewerActionButton::HandleClicked);
	// The button's own text: MakeButton puts one text block in it.
	LabelText = Cast<UTextBlock>(Button->GetChildAt(0));
	WidgetTree->RootWidget = Button;
}

void UViewerActionButton::Setup(EViewerAction InAction, const FString& Label, const FString& Tip)
{
	Build();
	Action = InAction;
	SetLabel(Label);
	Button->SetToolTipText(FText::FromString(Tip));
}

void UViewerActionButton::SetupIcon(EViewerAction InAction, EViewerIcon InIcon, const FString& Tip)
{
	Build();
	Action = InAction;
	IconWidget = WidgetTree->ConstructWidget<UViewerIcon>();
	IconWidget->SetIcon(InIcon);
	Button->SetContent(IconWidget);     // in place of the label
	LabelText = nullptr;
	Button->SetToolTipText(FText::FromString(Tip));
}

void UViewerActionButton::SetIcon(EViewerIcon InIcon)
{
	if (IconWidget)
	{
		IconWidget->SetIcon(InIcon);
	}
}

// --- the transport's icons ---

TSharedRef<SWidget> UViewerIcon::RebuildWidget()
{
	if (WidgetTree && !WidgetTree->RootWidget)
	{
		USizeBox* Size = WidgetTree->ConstructWidget<USizeBox>();
		WidgetTree->RootWidget = Size;
	}
	if (USizeBox* Size = Cast<USizeBox>(WidgetTree ? WidgetTree->RootWidget.Get() : nullptr))
	{
		// The animals need room to be told apart; play and pause are small.
		const bool bAnimal = Icon == EViewerIcon::Turtle || Icon == EViewerIcon::Rabbit;
		Size->SetWidthOverride(bAnimal ? 44.f : 30.f);
		Size->SetHeightOverride(bAnimal ? 30.f : 22.f);
	}
	return Super::RebuildWidget();
}

int32 UViewerIcon::NativePaint(const FPaintArgs& Args, const FGeometry& Geometry, const FSlateRect& CullingRect,
	FSlateWindowElementList& OutDrawElements, int32 LayerId, const FWidgetStyle& WidgetStyle, bool bParentEnabled) const
{
	const FVector2f Size(Geometry.GetLocalSize());
	const FLinearColor Colour = ViewerStyle::Text();
	const FSlateBrush* White = FCoreStyle::Get().GetBrush(TEXT("WhiteBrush"));
	// Shapes in a unit box (x right, y down) stretched over the widget.
	auto At = [&](float X, float Y) { return FVector2f(X * Size.X, Y * Size.Y); };
	const float Thick = FMath::Max(2.f, Size.Y / 12.f);
	auto Line = [&](TArray<FVector2f> Points, float Thickness)
	{
		FSlateDrawElement::MakeLines(OutDrawElements, LayerId, Geometry.ToPaintGeometry(), Points, ESlateDrawEffect::None, Colour, true, Thickness);
	};
	auto Disc = [&](float CX, float CY, float RX, float RY)
	{
		// Filled, as thin columns.
		for (float X = -RX; X <= RX; X += 0.5f / Size.X)
		{
			const float H = RY * FMath::Sqrt(FMath::Max(0.f, 1.f - (X / RX) * (X / RX)));
			Line({At(CX + X, CY - H), At(CX + X, CY + H)}, 1.f);
		}
	};
	auto Fill = [&](float X0, float Y0, float W, float H)
	{
		FSlateDrawElement::MakeBox(OutDrawElements, LayerId, Geometry.ToPaintGeometry(FVector2f(W * Size.X, H * Size.Y),
			FSlateLayoutTransform(At(X0, Y0))), White, ESlateDrawEffect::None, Colour);
	};
	switch (Icon)
	{
	case EViewerIcon::Play:
		// A filled triangle pointing right, as thin columns.
		for (float X = 0.30f; X <= 0.76f; X += 0.5f / Size.X)
		{
			const float Half = 0.36f * (0.76f - X) / 0.46f;
			Line({At(X, 0.5f - Half), At(X, 0.5f + Half)}, 1.f);
		}
		break;
	case EViewerIcon::Pause:
		Fill(0.30f, 0.16f, 0.14f, 0.68f);
		Fill(0.56f, 0.16f, 0.14f, 0.68f);
		break;
	case EViewerIcon::Turtle:
		// Facing right: a filled shell dome on a rim, a head out in front, two stubby legs, a tail.
		for (float X = -0.30f; X <= 0.30f; X += 0.5f / Size.X)
		{
			const float H = 0.46f * FMath::Sqrt(FMath::Max(0.f, 1.f - (X / 0.30f) * (X / 0.30f)));
			Line({At(0.44f + X, 0.68f - H), At(0.44f + X, 0.68f)}, 1.f);
		}
		Line({At(0.08f, 0.70f), At(0.80f, 0.70f)}, Thick);
		Disc(0.86f, 0.56f, 0.08f, 0.13f);
		Line({At(0.24f, 0.70f), At(0.20f, 0.92f)}, Thick);
		Line({At(0.62f, 0.70f), At(0.66f, 0.92f)}, Thick);
		Line({At(0.10f, 0.70f), At(0.02f, 0.62f)}, Thick);
		break;
	case EViewerIcon::Rabbit:
		// Facing right: a filled body, a filled head, two tall ears, a round tail.
		Disc(0.42f, 0.70f, 0.26f, 0.22f);
		Disc(0.72f, 0.48f, 0.11f, 0.17f);
		Disc(0.68f, 0.18f, 0.035f, 0.17f);
		Disc(0.78f, 0.18f, 0.035f, 0.17f);
		Disc(0.13f, 0.62f, 0.06f, 0.09f);
		Line({At(0.58f, 0.90f), At(0.74f, 0.92f)}, Thick);
		break;
	}
	return Super::NativePaint(Args, Geometry, CullingRect, OutDrawElements, LayerId + 1, WidgetStyle, bParentEnabled);
}

void UViewerActionButton::SetLabel(const FString& Label)
{
	Build();
	if (LabelText)
	{
		LabelText->SetText(FText::FromString(Label));
	}
}

void UViewerActionButton::HandleClicked()
{
	OnAction.ExecuteIfBound(Action);
}

TSharedRef<SWidget> UViewerTransport::RebuildWidget()
{
	Build();
	return Super::RebuildWidget();
}

void UViewerTransport::Build()
{
	if (!WidgetTree || WidgetTree->RootWidget)
	{
		return;
	}
	// Wraps onto a second line rather than squeezing when the view is narrow.
	UWrapBox* Row = WidgetTree->ConstructWidget<UWrapBox>();
	Row->SetInnerSlotPadding(FVector2D(6.f, 6.f));
	Row->SetHorizontalAlignment(HAlign_Center);
	auto Add = [this, Row](UViewerActionButton* Button)
	{
		Button->OnAction.BindLambda([this](EViewerAction Action) { OnAction.ExecuteIfBound(Action); });
		Row->AddChildToWrapBox(Button);
		return Button;
	};
	auto Text = [this](EViewerAction Action, const TCHAR* Label, const TCHAR* Tip)
	{
		UViewerActionButton* Button = WidgetTree->ConstructWidget<UViewerActionButton>();
		Button->Setup(Action, Label, Tip);
		return Button;
	};
	auto Icon = [this](EViewerAction Action, EViewerIcon Picture, const TCHAR* Tip)
	{
		UViewerActionButton* Button = WidgetTree->ConstructWidget<UViewerActionButton>();
		Button->SetupIcon(Action, Picture, Tip);
		return Button;
	};
	Add(Text(EViewerAction::Start, TEXT("|<"), TEXT("Back to the start (Home)")));
	Add(Text(EViewerAction::Back5, TEXT("-5 s"), TEXT("5 s back (J)")));
	Add(Text(EViewerAction::PreviousDecision, TEXT("<"), TEXT("One decision back (,)")));
	PlayButton = Add(Icon(EViewerAction::PlayPause, EViewerIcon::Play, TEXT("Play or pause (Space)")));
	Add(Text(EViewerAction::NextDecision, TEXT(">"), TEXT("One decision forward (.)")));
	Add(Text(EViewerAction::Forward5, TEXT("+5 s"), TEXT("5 s forward (L)")));
	// A gap between the two groups: where in the flight, then how fast.
	USpacer* Gap = WidgetTree->ConstructWidget<USpacer>();
	Gap->SetSize(FVector2D(24.f, 1.f));
	Row->AddChildToWrapBox(Gap);
	Add(Icon(EViewerAction::Slower, EViewerIcon::Turtle, TEXT("Slower ([)")));
	RateText = ViewerStyle::MakeText(WidgetTree, TEXT("1x"), ViewerStyle::ETextSize::Heading);
	RateText->SetColorAndOpacity(FSlateColor(ViewerStyle::Text()));
	RateText->SetToolTipText(FText::FromString(TEXT("Playback speed: simulated seconds per real second")));
	USizeBox* RateBox = WidgetTree->ConstructWidget<USizeBox>();
	RateBox->SetMinDesiredWidth(48.f);
	RateBox->SetContent(RateText);
	RateText->SetJustification(ETextJustify::Center);
	// On the dark panel, so it reads over a light floor as the buttons do.
	UBorder* RatePanel = ViewerStyle::MakePanel(WidgetTree);
	RatePanel->SetPadding(FMargin(6.f, 2.f));
	RatePanel->SetVerticalAlignment(VAlign_Center);
	RatePanel->SetContent(RateBox);
	UWrapBoxSlot* RateSlot = Row->AddChildToWrapBox(RatePanel);
	RateSlot->SetFillEmptySpace(false);
	Add(Icon(EViewerAction::Faster, EViewerIcon::Rabbit, TEXT("Faster (])")));
	WidgetTree->RootWidget = Row;
}

void UViewerTransport::SetRate(double Rate)
{
	Build();
	RateText->SetText(FText::FromString(FString::Printf(TEXT("%gx"), Rate)));
}

void UViewerTransport::SetPlaying(bool bPlaying)
{
	Build();
	if (PlayButton)
	{
		PlayButton->SetIcon(bPlaying ? EViewerIcon::Pause : EViewerIcon::Play);
	}
}

// --- the jumps ---

TSharedRef<SWidget> UViewerJumpBar::RebuildWidget()
{
	Build();
	return Super::RebuildWidget();
}

void UViewerJumpBar::Build()
{
	if (!WidgetTree || WidgetTree->RootWidget)
	{
		return;
	}
	UVerticalBox* Column = WidgetTree->ConstructWidget<UVerticalBox>();
	UTextBlock* Caption = ViewerStyle::MakeText(WidgetTree, TEXT("Jump to"));
	Caption->SetColorAndOpacity(FSlateColor(ViewerStyle::QuietText()));
	Column->AddChildToVerticalBox(Caption)->SetPadding(FMargin(0.f, 0.f, 0.f, 4.f));
	auto Add = [&](EViewerAction Action, const TCHAR* Label, const TCHAR* Tip)
	{
		UViewerActionButton* Button = WidgetTree->ConstructWidget<UViewerActionButton>();
		Button->Setup(Action, Label, Tip);
		Button->OnAction.BindLambda([this](EViewerAction Pressed) { OnAction.ExecuteIfBound(Pressed); });
		Column->AddChildToVerticalBox(Button)->SetPadding(FMargin(0.f, 0.f, 0.f, 4.f));
		return Button;
	};
	SphereButton = Add(EViewerAction::JumpLowestClearance, TEXT("Closest to a sphere"), TEXT("Where the drone came closest to a sphere"));
	Add(EViewerAction::JumpFirstContact, TEXT("First contact"), TEXT("The first thing the drone touched in the air"));
	NoteText = ViewerStyle::MakeText(WidgetTree, FString());
	NoteText->SetColorAndOpacity(FSlateColor(ViewerStyle::QuietText()));
	NoteText->SetAutoWrapText(true);
	Column->AddChildToVerticalBox(NoteText)->SetPadding(FMargin(0.f, 6.f, 0.f, 0.f));
	WidgetTree->RootWidget = Column;
}

void UViewerJumpBar::OfferSpheres(bool bOffer)
{
	Build();
	SphereButton->SetVisibility(bOffer ? ESlateVisibility::Visible : ESlateVisibility::Collapsed);
}

bool UViewerJumpBar::OffersSpheres() const
{
	return SphereButton && SphereButton->IsVisible();
}

void UViewerJumpBar::SetNote(const FString& Note)
{
	Build();
	NoteText->SetText(FText::FromString(Note));
}
