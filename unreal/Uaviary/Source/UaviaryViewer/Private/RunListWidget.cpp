#include "RunListWidget.h"

#include "Blueprint/WidgetTree.h"
#include "Components/Border.h"
#include "Components/Button.h"
#include "Components/ScrollBox.h"
#include "Components/TextBlock.h"
#include "Components/VerticalBox.h"
#include "Components/VerticalBoxSlot.h"
#include "ViewerStyle.h"

void URunButton::Setup(const UaviaryViewer::FRun& Run, FSimpleDelegate OnChosen)
{
	Chosen = MoveTemp(OnChosen);
	const FString When = Run.StartedUtc.Left(16).Replace(TEXT("T"), TEXT(" "));
	const FString Note = !Run.Problem.IsEmpty() ? Run.Problem
		: FString::Printf(TEXT("%s UTC   %s"), *When, Run.Status == TEXT("pass") ? TEXT("passed") : TEXT("failed"));
	UButton* Button = ViewerStyle::MakeButton(WidgetTree, FString::Printf(TEXT("%s      %s"), *Run.Title, *Note));
	Button->SetIsEnabled(Run.Problem.IsEmpty());
	Button->OnClicked.AddDynamic(this, &URunButton::HandleClicked);
	WidgetTree->RootWidget = Button;
}

void URunButton::HandleClicked()
{
	Chosen.ExecuteIfBound();
}

TSharedRef<SWidget> URunListWidget::RebuildWidget()
{
	Build();
	return Super::RebuildWidget();
}

void URunListWidget::Build()
{
	if (!WidgetTree || WidgetTree->RootWidget)
	{
		return;
	}
	UBorder* Panel = ViewerStyle::MakePanel(WidgetTree);
	Panel->SetPadding(FMargin(64.f, 48.f));
	UScrollBox* Scroll = WidgetTree->ConstructWidget<UScrollBox>();
	Column = WidgetTree->ConstructWidget<UVerticalBox>();
	Column->AddChildToVerticalBox(ViewerStyle::MakeText(WidgetTree, TEXT("Watch a run"), ViewerStyle::ETextSize::Title));
	Problem = ViewerStyle::MakeText(WidgetTree, FString());
	Problem->SetColorAndOpacity(FSlateColor(ViewerStyle::Warning()));
	Column->AddChildToVerticalBox(Problem);
	Scroll->AddChild(Column);
	Panel->SetContent(Scroll);
	WidgetTree->RootWidget = Panel;
}

void URunListWidget::Add(const FString& Heading, const TArray<UaviaryViewer::FRun>& Runs, const FString& EmptyNote)
{
	Build();
	Column->AddChildToVerticalBox(ViewerStyle::MakeText(WidgetTree, Heading, ViewerStyle::ETextSize::Heading))->SetPadding(FMargin(0.f, 24.f, 0.f, 8.f));
	if (Runs.IsEmpty())
	{
		UTextBlock* Note = ViewerStyle::MakeText(WidgetTree, EmptyNote);
		Note->SetColorAndOpacity(FSlateColor(ViewerStyle::QuietText()));
		Column->AddChildToVerticalBox(Note);
	}
	for (const UaviaryViewer::FRun& Run : Runs)
	{
		URunButton* Button = WidgetTree->ConstructWidget<URunButton>();
		Button->Setup(Run, FSimpleDelegate::CreateWeakLambda(this, [this, Folder = Run.Folder] { OnChosen.ExecuteIfBound(Folder); }));
		UVerticalBoxSlot* Place = Column->AddChildToVerticalBox(Button);
		Place->SetHorizontalAlignment(HAlign_Left);
		Place->SetPadding(FMargin(0.f, 0.f, 0.f, 6.f));
	}
}

void URunListWidget::SetProblem(const FString& Text)
{
	Build();
	Problem->SetText(FText::FromString(Text));
}

TArray<FString> URunListWidget::Lines() const
{
	TArray<FString> Found;
	auto Read = [&Found](UWidget* Widget)
	{
		if (const UTextBlock* Text = Cast<UTextBlock>(Widget); Text && !Text->GetText().IsEmpty())
		{
			Found.Add(Text->GetText().ToString());
		}
	};
	WidgetTree->ForEachWidget([&](UWidget* Widget)
	{
		Read(Widget);
		if (const URunButton* Button = Cast<URunButton>(Widget))
		{
			Button->WidgetTree->ForEachWidget(Read);
		}
	});
	return Found;
}
