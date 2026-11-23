% You are given a pair of synthetic images Im1, Im2 and a pair of brain MRI images brain1 and brain2,
% which can be found in “hw7data.mat”. Using Im1 and brain1 as the fixed images,
% register Im2 to Im1 and brain2 to brain1 using the following methods:

hw7data = load('../data/hw7data.mat');
Im1 = hw7data.Im1;
Im2 = hw7data.Im2;
brain1 = hw7data.brain1;
brain2 = hw7data.brain2;

function registerImages(fixed, moving, pairName)
    % 1.
    % Use rigid transformation for registration. The Matlab function is “imregister”.
    [optimizer,metric] = imregconfig("monomodal");
    imageReg = imregister(moving, fixed, "rigid", optimizer, metric);

    % 2.
    % Use demons algorithm directly to the image pairs. The Matlab function is “imregdemons”.
    [~,demons] = imregdemons(moving,fixed);

    % 3.
    % Perform rigid registration first, then use demons algorithm to register the rigid registered moving image to the fixed image.
    [~,regDemons] = imregdemons(imageReg,fixed);

    % To evaluate the performance, do the following:
    % 1.
    % Calculate Mean Squared Error (MSE) between the registered moving image and the fixed image using “immse”.
    fprintf("\n%s MSE\n", pairName);
    fprintf("Moving/Fixed:      %.6f\n", immse(moving, fixed));
    fprintf("Rigid:             %.6f\n", immse(imageReg, fixed));
    fprintf("Demons:            %.6f\n", immse(demons, fixed));
    fprintf("Rigid + Demons:    %.6f\n", immse(regDemons, fixed));

    % 2.
    % Visual evaluation:
    figure;
    tiledlayout(3, 4);

    nexttile(1);
    imshow(fixed, [])
    title('Fixed Image');

    nexttile(2);
    imshow(moving, [])
    title('Moving Image');

    nexttile(5);
    imshow(imageReg, [])
    title('Rigid Registered Image');

    nexttile(6);
    imshow(demons, [])
    title('Demons Image');

    nexttile(9);
    imshow(regDemons, [])
    title('Demons Registered Image');

    ax = nexttile;
    ax.Visible = 'off';

    %     (a)
    %     Display the Overlay Views using “imshowpair”.
    nexttile(3);
    imshowpair(imageReg, fixed)
    title('Rigid Overlay View');

    nexttile(7);
    imshowpair(demons, fixed)
    title('Demons Overlay View');

    nexttile(11);
    imshowpair(regDemons, fixed)
    title('Rigid + Demons Overlay View');

    %     (b)
    %     Display the Absolute Difference Map using “imabsdiff”.
    nexttile(4);
    imshow(imabsdiff(imageReg, fixed))
    title('Rigid Absolute Difference Map');

    nexttile(8);
    imshow(imabsdiff(demons, fixed))
    title('Demons Absolute Difference Map');

    nexttile(12);
    imshow(imabsdiff(regDemons, fixed))
    title('Rigid + Demons Absolute Difference Map');
end

registerImages(Im1, Im2, 'Synthetic Images');
registerImages(brain1, brain2, 'Brain MRIs');

%{

Compare the registration results from different methods and comment on the performance.

Synthetic Images MSE
Moving/Fixed:      8262.863770
Rigid:             227.499837
Demons:            3453.415829
Rigid + Demons:    14.553288

Brain MRIs MSE
Moving/Fixed:      31386.575962
Rigid:             6159.345199
Demons:            2819.196997
Rigid + Demons:    2090.948441

--------------------------------------
Synthetic Images - Results and Comments
--------------------------------------
Im1 is a white oval with a gray oval in the middle. Im2 has the same white oval shifted up and to the right,
but with a gray circle in the middle rather than a gray oval.

Rigid registration allows for only translation and rotation. Given that the white ovals are identical,
rigid registration successfully aligns them, but is unable to correct the difference between the gray
oval and circle. This can clearly be seen in the Overlay View and Absolute Difference Map.

Demons algorithm pushes and pulls the edges of the moving image towards the fixed image. Because the moving
image starts above the fixed image, the resulting Demons Image looks as if it's been smeared down
towards the fixed image.

When combined, the rigid registration aligns the white ovals and then the demons algorithm pushes and pulls
the edges of the gray circle until they match the gray oval.

Rigid registration has better MSE than Demons algorithm because the shapes are already so similar that, once
they are overlapped, their difference is small. Whereas Demons pulls and distorts the oval and never reaches
a proper overlap. The combined option performs the best because each algorithm does what it's best at. Rigid
registration aligns the images and then demons cleans up the edges.

--------------------------------------
Brain Images - Results and Comments
--------------------------------------
Brain1 is a top down MRI of a brain. Brain2 is a slightly rotated image of a different slice of the same brain
or maybe a slice at the same level but from a different brain.

Rigid registration aligns the brains well, but is unable to correct the differences due to the slices themselves
being different.

Demons registration is more successful at rotating Brain2 than it was translating and rotating Im2. However,
there is still smearing around some of the dark tendrils within the brain. Since Demons algorithm tends
to preserve topology, most of the smearing can be seen around tendrils that are not topologically identical.

For the brain images, Demons has a lower MSE than Rigid. The difference in each algorithm's performance between
the brains and the synthetic images was likely due to the lack of translation. This diminished global smearing for
Demons and allowed it to reshape local edges successfully. Rigid registration has no way to resolve local edge
differences and so, without any major translations to do, it lost its advantage.
The combined registration again performs best for the same reasons that it performed best on the Synthetic Images.

%}
