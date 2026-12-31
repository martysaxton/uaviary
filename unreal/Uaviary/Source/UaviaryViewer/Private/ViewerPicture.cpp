#include "ViewerPicture.h"

#include "Blueprint/WidgetTree.h"
#include "Components/SizeBox.h"
#include "Engine/Texture2D.h"
#include "Engine/TextureRenderTarget2D.h"
#include "Rendering/DrawElements.h"

FColor UViewerPicture::Colour(uint16 Millimetres)
{
	if (Millimetres == 0)
	{
		return FColor::Black;
	}
	static const FLinearColor Steps[] = {{.75f, .02f, .02f}, {1.f, .55f, 0.f}, {.85f, .9f, .05f}, {.05f, .7f, .3f}, {.05f, .45f, .9f}, {.06f, .06f, .35f}};
	const double At = FMath::Min(Millimetres / 1000. / FarM, 1.) * (UE_ARRAY_COUNT(Steps) - 1);
	const int32 I = FMath::Min(FMath::FloorToInt32(At), static_cast<int32>(UE_ARRAY_COUNT(Steps)) - 2);
	return FMath::Lerp(Steps[I], Steps[I + 1], static_cast<float>(At - I)).ToFColor(true);
}

TSharedRef<SWidget> UViewerPicture::RebuildWidget()
{
	if (WidgetTree && !WidgetTree->RootWidget)
	{
		WidgetTree->RootWidget = WidgetTree->ConstructWidget<USizeBox>();
	}
	return Super::RebuildWidget();
}

int32 UViewerPicture::NativePaint(const FPaintArgs& Args, const FGeometry& Geometry, const FSlateRect& CullingRect,
	FSlateWindowElementList& Out, int32 LayerId, const FWidgetStyle& WidgetStyle, bool bParentEnabled) const
{
	if (Shown)
	{
		// A camera's picture leaves its opacity at zero.
		FSlateDrawElement::MakeBox(Out, LayerId, Geometry.ToPaintGeometry(), &Brush, ESlateDrawEffect::IgnoreTextureAlpha);
	}
	return Super::NativePaint(Args, Geometry, CullingRect, Out, LayerId + 1, WidgetStyle, bParentEnabled);
}

void UViewerPicture::SetCamera(UTextureRenderTarget2D* Target)
{
	Shown = Target;
	Brush.SetResourceObject(Target);
}

void UViewerPicture::SetDepth(int32 Width, int32 Height, TConstArrayView<uint16> Millimetres)
{
	if (Millimetres.IsEmpty() || Millimetres.Num() != Width * Height)
	{
		Clear();
		return;
	}
	if (!Depth || Depth->GetSizeX() != Width || Depth->GetSizeY() != Height)
	{
		Depth = UTexture2D::CreateTransient(Width, Height, PF_B8G8R8A8);
		Depth->Filter = TF_Nearest;
		Depth->SRGB = true;
		Depth->UpdateResource();
	}
	FColor* Pixels = new FColor[Millimetres.Num()];
	for (int32 I = 0; I < Millimetres.Num(); ++I)
	{
		Pixels[I] = Colour(Millimetres[I]);
	}
	Depth->UpdateTextureRegions(0, 1, new FUpdateTextureRegion2D(0, 0, 0, 0, Width, Height), Width * 4, 4, reinterpret_cast<uint8*>(Pixels),
		[](uint8* Data, const FUpdateTextureRegion2D* Regions)
		{
			delete[] reinterpret_cast<FColor*>(Data);
			delete Regions;
		});
	Shown = Depth;
	Brush.SetResourceObject(Depth);
}
